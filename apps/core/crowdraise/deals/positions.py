"""Private positions (NEGO-F06).

SECURITY RULE (SEC-3, SEC-9): this module is the only place that reads `PrivatePosition`. No view, serializer, admin,
export, log line, notification or AI prompt builder may query the table another way. `for_party` returns one party's
rows; `both_for_term` returns both parties' rows for one term and may be called only from code inside
`crowdraise/deals` (the overlap check in NEGO-F10). A test greps for `PrivatePosition.objects` outside this file.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.db import transaction
from rest_framework.exceptions import ValidationError

from crowdraise.audit import services as audit
from crowdraise.deals import terms
from crowdraise.deals.models import Deal, Direction, PrivatePosition
from crowdraise.deals.term_service import locked
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

MAX_POSITIONS = 8
ChangeHook = Callable[[Deal, str, set[str]], None]
on_change: list[ChangeHook] = []  # fn(deal, party, changed_keys); NEGO-F10 appends its episode check


def for_party(deal: Deal, party: str) -> list[PrivatePosition]:
    """`party`'s own positions, in canonical term order."""
    rows = list(PrivatePosition.objects.filter(deal=deal, party=party))
    return sorted(rows, key=lambda r: terms.TERM_KEYS.index(r.term_key))


def both_for_term(deal: Deal, term_key: str) -> dict[str, PrivatePosition]:
    """Both parties' rows for one term, keyed by party. Internal use by the overlap check only."""
    return {row.party: row for row in PrivatePosition.objects.filter(deal=deal, term_key=term_key)}


def shape(row: PrivatePosition) -> dict[str, Any]:
    from crowdraise.deals.messages import iso

    return {
        "term_key": row.term_key,
        "limit_value": format(row.limit_value.normalize(), "f") if row.limit_value else "0",
        "direction": row.direction,
        "updated_at": iso(row.updated_at),
    }


def own_view(deal: Deal, party: str) -> dict[str, Any]:
    return {"positions": [shape(r) for r in for_party(deal, party)], "numeric_term_keys": list(terms.NUMERIC_KEYS)}


def _clean(items: list[dict[str, Any]]) -> dict[str, tuple[Decimal, str]]:
    if len(items) > MAX_POSITIONS:
        raise ValidationError({"positions": [f"At most {MAX_POSITIONS} positions."]})
    cleaned: dict[str, tuple[Decimal, str]] = {}
    for item in items:
        key = item["term_key"]
        if key not in terms.NUMERIC_KEYS:
            raise ValidationError({"positions": [f"term_key '{key}' cannot have a position."]})
        if key in cleaned:
            raise ValidationError({"positions": [f"Duplicate term_key '{key}'."]})
        try:
            normalised = terms.validate_value(key, item["limit_value"])
        except DomainError as exc:
            raise ValidationError({"positions": [f"{key}: {exc.details['fields']['value'][0]}"]}) from None
        cleaned[key] = (Decimal(str(normalised)), item["direction"])
    return cleaned


def replace_for_party(deal: Deal, party: str, actor: Any, items: list[dict[str, Any]]) -> list[PrivatePosition]:
    """Replace the party's whole set: omitted keys are deleted, an empty list clears everything."""
    cleaned = _clean(items)
    with transaction.atomic():
        row = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if locked(row):
            raise DomainError(
                "deal_locked", "Positions can no longer be changed on this deal.", 409, {"status": row.status}
            )
        existing = {r.term_key: r for r in PrivatePosition.objects.filter(deal=row, party=party)}
        changed: set[str] = set(existing) - set(cleaned)
        PrivatePosition.objects.filter(deal=row, party=party).exclude(term_key__in=cleaned).delete()
        for key, (value, direction) in cleaned.items():
            current = existing.get(key)
            if current is None:
                PrivatePosition.objects.create(
                    deal=row, party=party, term_key=key, limit_value=value, direction=direction
                )
                changed.add(key)
            elif current.limit_value != value or current.direction != direction:
                current.limit_value, current.direction = value, direction
                current.save()
                changed.add(key)
        audit.record(
            actor=actor,
            action="deal.positions_changed",
            target_type="deal",
            target_id=row.pk,
            data={"deal_id": str(row.pk), "count": len(cleaned)},
        )
        rt.publish(f"room:{row.pk}:party:{party}", "positions.updated", {"count": len(cleaned)})
        for hook in on_change:
            hook(row, party, changed)
    return for_party(deal, party)


__all__ = ["Direction", "both_for_term", "for_party", "own_view", "replace_for_party"]
