"""The deal status machine. Every status change in the module goes through `transition`."""

from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.deals.models import Deal, DealStatus
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

S = DealStatus
ALLOWED: dict[str, tuple[str, ...]] = {
    S.OPEN: (S.SUMMARY_PENDING, S.ABANDONED),
    S.SUMMARY_PENDING: (S.OPEN, S.AGREED, S.ABANDONED),
    S.AGREED: (S.CONTRACTING, S.OPEN, S.ABANDONED),
    S.CONTRACTING: (S.CONTRACTED, S.OPEN, S.ABANDONED),
    S.CONTRACTED: (),
    S.ABANDONED: (),
}


def transition(deal: Deal, to: str, *, actor_party: str | None = None, reason: str | None = None) -> Deal:
    """Move `deal` to `to`: lock the row, check the table, bump `version`, save, publish `deal.updated` after commit.

    Moving to `abandoned` also records who and why. Raises `409 illegal_transition` with `details {from, to}`.
    """
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if to not in ALLOWED[locked.status]:
            raise DomainError(
                "illegal_transition",
                f"A deal cannot move from {locked.status} to {to}.",
                409,
                {"from": locked.status, "to": to},
            )
        locked.status = to
        locked.version += 1
        fields = ["status", "version", "updated_at"]
        if to == S.ABANDONED:
            locked.abandoned_by, locked.abandoned_reason, locked.abandoned_at = actor_party, reason, timezone.now()
            fields += ["abandoned_by", "abandoned_reason", "abandoned_at"]
        locked.save(update_fields=fields)
        payload: dict[str, Any] = {"status": locked.status, "version": locked.version}
        rt.publish(f"room:{locked.pk}", "deal.updated", payload)
    for name in (*fields, "contract_id"):
        setattr(deal, name, getattr(locked, name))
    return deal
