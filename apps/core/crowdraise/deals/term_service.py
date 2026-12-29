"""Shared terms: propose, change, remove and list (NEGO-F04)."""

import importlib
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from crowdraise.audit import services as audit
from crowdraise.deals import terms
from crowdraise.deals.messages import iso
from crowdraise.deals.models import Deal, DealStatus, Proposer, Term, TermState
from crowdraise.platform import rt, settings_service
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import VersionConflict

logger = structlog.get_logger(__name__)

EDITABLE = (DealStatus.OPEN, DealStatus.SUMMARY_PENDING)


def shape(term: Term) -> dict[str, Any]:
    """The one term shape used by REST and WebSocket. The other party's positions never appear."""
    return {
        "key": term.key,
        "label": terms.TERM_SPECS[term.key].label,
        "value": term.value,
        "state": term.state,
        "version": term.version,
        "proposed_by": term.proposed_by,
        "founder_agreed": term.founder_agreed_version == term.version,
        "investor_agreed": term.investor_agreed_version == term.version,
        "discussion_count": term.discussion_count,
        "updated_at": iso(term.updated_at),
    }


def _snapshot(term: Term) -> dict[str, Any]:
    return {"value": term.value, "version": term.version, "state": term.state}


def locked(deal: Deal) -> bool:
    return deal.status not in EDITABLE


def list_terms(deal: Deal) -> dict[str, Any]:
    rows = {t.key: t for t in Term.objects.filter(deal=deal)}
    return {
        "terms": [shape(rows[key]) for key in terms.TERM_KEYS if key in rows],
        "deal_status": deal.status,
        "locked": locked(deal),
    }


def current_instrument(deal: Deal) -> str | None:
    row = Term.objects.filter(deal=deal, key="instrument").values_list("value", flat=True).first()
    return row if isinstance(row, str) else None


def allowed_keys(deal: Deal, instrument: str | None = None) -> dict[str, Any]:
    """Which term keys the panel offers: all of them in open mode, the template set in `template_only` mode."""
    mode = "template_only" if settings_service.get("LEGAL_DRAFTING_MODE") == "template_only" else "open"
    instrument = instrument if instrument is not None else current_instrument(deal)
    if mode == "open":
        return {"mode": mode, "instrument": instrument, "allowed_term_keys": list(terms.TERM_KEYS), "source": "all"}
    keys, source = _template_keys(instrument)
    return {"mode": mode, "instrument": instrument, "allowed_term_keys": terms.ordered(keys), "source": source}


def _template_keys(instrument: str | None) -> tuple[set[str], str]:
    try:  # LEGAL-F02 exposes `legal.template_terms(instrument)` once it exists
        legal = importlib.import_module("crowdraise.legal")
        found = legal.template_terms(instrument)
        if found is not None:  # None: no approved template for this instrument
            return set(found), "legal"
    except (ImportError, AttributeError):
        pass
    keys = set(terms.DEFAULT_TEMPLATE_TERMS["common"])
    keys |= set(terms.DEFAULT_TEMPLATE_TERMS.get(instrument or "", ()))
    return keys, "default"


def _check_key(key: str) -> None:
    if key not in terms.TERM_SPECS:
        raise ValidationError({"key": ["Unknown term key."]})


def _version_conflict(term: Term | None) -> VersionConflict:
    return VersionConflict(term.version if term else None)


def propose_or_change(
    deal: Deal,
    *,
    key: str,
    value: Any,
    base_version: int | None,
    proposed_by: str,
    actor: Any = None,
) -> tuple[Term, bool]:
    """Create the term or change its value. Returns `(term, created)`. `proposed_by` is the caller's party, or
    `orchestrator` (NEGO-F09), which uses this same path without a participant."""
    _check_key(key)
    with transaction.atomic():
        row = Deal.objects.select_for_update().get(pk=deal.pk)
        if locked(row):
            raise DomainError(
                "deal_locked", "Terms can no longer be changed on this deal.", 409, {"status": row.status}
            )
        normalised = terms.validate_value(key, value)
        allowed = allowed_keys(row, normalised if key == "instrument" else None)
        if key not in allowed["allowed_term_keys"]:
            raise DomainError(
                "term_not_in_template",
                "This term is not part of the contract template.",
                422,
                {"key": key, "allowed_term_keys": allowed["allowed_term_keys"]},
            )
        term = Term.objects.select_for_update().filter(deal=row, key=key).first()
        if term is None:
            term = Term.objects.create(deal=row, key=key, value=normalised, proposed_by=proposed_by)
            _audit(actor, "deal.term_proposed", row, key, term.version)
            terms.run_hooks(row, term, "created", None)
            rt.publish(f"room:{row.pk}", "term.updated", {"term": shape(term)})
            return term, True
        if base_version is None:
            raise ValidationError({"base_version": ["This field is required when the term already exists."]})
        if base_version != term.version:
            raise _version_conflict(term)
        if term.value == normalised:
            return term, False
        previous = _snapshot(term)
        now = timezone.now()
        term.value = normalised
        term.version += 1
        term.state = TermState.UNDER_DISCUSSION
        term.founder_agreed_version = term.investor_agreed_version = None
        term.proposed_by = proposed_by
        term.discussion_started_at = term.discussion_started_at or now
        term.last_changed_at = now
        term.save()
        _audit(actor, "deal.term_changed", row, key, term.version)
        terms.run_hooks(row, term, "value_changed", previous)
        rt.publish(f"room:{row.pk}", "term.updated", {"term": shape(term)})
        return term, False


def upsert_from_orchestrator(deal: Deal, *, key: str, value: Any) -> str | None:
    """Apply one extracted candidate (NEGO-F09). Returns `created`, `changed` or `None` (left untouched).

    The orchestrator creates `pending` terms and updates only its own unagreed proposals. It never sets an agreement
    and never touches a human proposal or a confirmed term. Runs in the caller's transaction; raises `DomainError`
    when the value or the key is not acceptable (the caller drops the candidate)."""
    _check_key(key)
    with transaction.atomic():
        row = Deal.objects.select_for_update().get(pk=deal.pk)
        if row.status != DealStatus.OPEN:
            raise DomainError(
                "deal_locked", "Terms can no longer be changed on this deal.", 409, {"status": row.status}
            )
        normalised = terms.validate_value(key, value)
        allowed = allowed_keys(row, normalised if key == "instrument" else None)
        if key not in allowed["allowed_term_keys"]:
            raise DomainError("term_not_in_template", "This term is not part of the contract template.", 422)
        term = Term.objects.select_for_update().filter(deal=row, key=key).first()
        if term is None:
            term = Term.objects.create(deal=row, key=key, value=normalised, proposed_by=Proposer.ORCHESTRATOR)
            _audit(None, "deal.term_proposed", row, key, term.version)
            terms.run_hooks(row, term, "created", None)
            rt.publish(f"room:{row.pk}", "term.updated", {"term": shape(term)})
            return "created"
        untouchable = (
            term.proposed_by != Proposer.ORCHESTRATOR
            or term.state == TermState.CONFIRMED
            or term.founder_agreed_version is not None
            or term.investor_agreed_version is not None
            or term.value == normalised
        )
        if untouchable:
            return None
        previous = _snapshot(term)
        now = timezone.now()
        term.value = normalised
        term.version += 1
        term.state = TermState.UNDER_DISCUSSION
        term.discussion_started_at = term.discussion_started_at or now
        term.last_changed_at = now
        term.save()
        _audit(None, "deal.term_changed", row, key, term.version)
        terms.run_hooks(row, term, "value_changed", previous)
        rt.publish(f"room:{row.pk}", "term.updated", {"term": shape(term)})
        return "changed"


def count_mentions(deal: Deal, mentioned: dict[str, int]) -> list[str]:
    """Add discussion counts (`key -> number of mentions`) to existing unconfirmed terms (NEGO-F09). A pending term
    reaching two mentions becomes `under_discussion`. Returns the keys that were counted. Runs in the caller's
    transaction."""
    counted: list[str] = []
    now = timezone.now()
    for term in (
        Term.objects.select_for_update().filter(deal=deal, key__in=list(mentioned)).exclude(state=TermState.CONFIRMED)
    ):
        term.discussion_count += mentioned[term.key]
        if term.state == TermState.PENDING and term.discussion_count >= 2:
            term.state = TermState.UNDER_DISCUSSION
            term.discussion_started_at = term.discussion_started_at or now
        term.save()
        rt.publish(f"room:{deal.pk}", "term.updated", {"term": shape(term)})
        counted.append(term.key)
    return terms.ordered(set(counted))


def remove(deal: Deal, *, key: str, base_version: int | None, actor: Any = None) -> None:
    _check_key(key)
    with transaction.atomic():
        row = Deal.objects.select_for_update().get(pk=deal.pk)
        if locked(row):
            raise DomainError(
                "deal_locked", "Terms can no longer be changed on this deal.", 409, {"status": row.status}
            )
        term = Term.objects.select_for_update().filter(deal=row, key=key).first()
        if term is None:
            raise DomainError("not_found", "Not found.", 404)
        if base_version is None:
            raise ValidationError({"base_version": ["This parameter is required."]})
        if base_version != term.version:
            raise _version_conflict(term)
        previous = _snapshot(term)
        term.delete()
        audit.record(
            actor=actor,
            action="deal.term_removed",
            target_type="deal",
            target_id=row.pk,
            data={"deal_id": str(row.pk), "key": key},
        )
        terms.run_hooks(row, term, "removed", previous)
        rt.publish(f"room:{row.pk}", "term.removed", {"key": key})


def agree(deal: Deal, *, party: str, actor: Any, key: str, version: int) -> Term:
    """Record `party`'s agreement to the term's current version; both agreeing confirms it (NEGO-F05)."""
    if key not in terms.TERM_SPECS:
        raise DomainError("not_found", "Not found.", 404)
    with transaction.atomic():
        row = Deal.objects.select_for_update().get(pk=deal.pk)
        if locked(row):
            raise DomainError(
                "deal_locked", "Terms can no longer be changed on this deal.", 409, {"status": row.status}
            )
        term = Term.objects.select_for_update().filter(deal=row, key=key).first()
        if term is None:
            raise DomainError("not_found", "Not found.", 404)
        if version != term.version:
            raise _version_conflict(term)
        column = f"{party}_agreed_version"
        if getattr(term, column) == version:
            return term
        setattr(term, column, version)
        confirmed = term.founder_agreed_version == term.investor_agreed_version == term.version
        if confirmed:
            term.state = TermState.CONFIRMED
            term.discussion_count = 0
            term.discussion_started_at = None
        term.save()
        audit.record(
            actor=actor,
            action="deal.term_agreed",
            target_type="deal",
            target_id=row.pk,
            data={"deal_id": str(row.pk), "key": key, "version": version, "party": party},
        )
        terms.run_hooks(row, term, "confirmed" if confirmed else "agreed", None)
        rt.publish(f"room:{row.pk}", "term.updated", {"term": shape(term)})
        return term


def _audit(actor: Any, action: str, deal: Deal, key: str, version: int) -> None:
    audit.record(
        actor=actor,
        action=action,
        target_type="deal",
        target_id=deal.pk,
        data={"deal_id": str(deal.pk), "key": key, "version": version},
    )


__all__ = [
    "Proposer",
    "agree",
    "allowed_keys",
    "count_mentions",
    "list_terms",
    "propose_or_change",
    "remove",
    "shape",
    "upsert_from_orchestrator",
]
