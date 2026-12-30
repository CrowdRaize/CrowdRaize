"""Contract creation (CNTR-F01). Lifecycle transitions are CNTR-F02."""

import copy
import json
import logging
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from crowdraise import deals, events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as c
from crowdraise.contracts import guards, transitions
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.contracts.realtime import publish_contract_state
from crowdraise.deals.models import Deal, DealStatus
from crowdraise.notifications import notify
from crowdraise.platform import settings_service
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import VersionConflict

logger = logging.getLogger(__name__)


def _invalid(fields: dict[str, list[str]]) -> DomainError:
    return DomainError("summary_invalid", "The confirmed summary cannot become a contract.", 422, {"fields": fields})


def _fee_rates(summary: Any) -> dict[str, str]:
    rates = summary.fee_rates or {}
    investor = rates.get("investor_fee_pct") or settings_service.get("platform_fee_investor_pct")
    founder = rates.get("founder_fee_pct") or settings_service.get("platform_fee_founder_pct")
    return {"investor_pct": f"{Decimal(str(investor)):.2f}", "founder_pct": f"{Decimal(str(founder)):.2f}"}


def _validated_terms(terms: dict[str, Any]) -> tuple[int, date | None]:
    """Defensive re-check of what NEGO-F12 already validated. Returns (cooling_off_days, term_end_date)."""
    problems: dict[str, list[str]] = {}
    if terms.get("instrument") not in c.INSTRUMENT_LABELS:
        problems["instrument"] = ["Unknown instrument."]
    amount = terms.get("investment_amount")
    if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
        problems["investment_amount"] = ["Must be a positive whole number of minor units."]
    if terms.get("funding_mode") not in c.FUNDING_MODES:
        problems["funding_mode"] = ["Must be lump_sum or phased."]
    days = terms.get("cooling_off_days", c.DEFAULT_COOLING_OFF_DAYS)
    if not isinstance(days, int) or isinstance(days, bool) or not 0 <= days <= c.MAX_COOLING_OFF_DAYS:
        problems["cooling_off_days"] = [f"Must be a whole number from 0 to {c.MAX_COOLING_OFF_DAYS}."]
    end: date | None = None
    if terms.get("term_end_date"):
        try:
            end = date.fromisoformat(str(terms["term_end_date"]))
        except ValueError:
            problems["term_end_date"] = ["Must be an ISO date (YYYY-MM-DD)."]
    if problems:
        raise _invalid(problems)
    return days, end


def create_from_deal(deal: Deal, *, actor: Any, reason: str | None = None) -> Contract:
    """Create the DRAFT contract for an agreed deal, in one transaction (CNTR-F01 rule 5)."""
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).select_related("startup").get(pk=deal.pk)
        existing = Contract.objects.exclude(status__in=c.TERMINAL).filter(deal=locked).first()
        if existing is not None:
            raise DomainError(
                "contract_exists", "This deal already has a contract.", 409, {"contract_id": str(existing.pk)}
            )
        summary = deals.confirmed_summary(locked) if locked.status == DealStatus.AGREED else None
        if summary is None:
            raise DomainError("deal_not_agreed", "The deal has no confirmed summary yet.", 409)
        terms: dict[str, Any] = copy.deepcopy(summary.terms)
        currency = str(terms.get("currency", c.SUPPORTED_CURRENCY)).upper()
        if currency != c.SUPPORTED_CURRENCY:
            raise DomainError("unsupported_currency", "Only USD contracts are supported.", 422)
        cooling_days, term_end = _validated_terms(terms)
        terms["currency"] = currency
        terms["fees"] = _fee_rates(summary)
        contract = Contract.objects.create(
            deal=locked,
            summary_version=summary.version,
            title=f"{locked.startup.name}: {c.INSTRUMENT_LABELS[terms['instrument']]} agreement",
            terms_snapshot=terms,
            currency=currency,
            funding_mode=terms["funding_mode"],
            cooling_off_days=cooling_days,
            term_end_date=term_end,
            founder_id=locked.founder_id,
            investor_id=locked.investor_id,
            startup_id=locked.startup_id,
        )
        actor_kind, actor_id = _actor_of(actor)
        ContractTransition.objects.create(
            contract=contract,
            from_status=None,
            to_status=c.DRAFT,
            event="created",
            actor_kind=actor_kind,
            actor_id=actor_id,
            reason=reason or "",
            status_version=1,
        )
        audit.record(
            actor=actor,
            action="contract.created",
            target_type="contract",
            target_id=contract.pk,
            data={"deal_id": str(locked.pk), "summary_version": summary.version},
            reason=reason,
        )
        events.emit(
            "contract.created",
            {
                "contract_id": str(contract.pk),
                "deal_id": str(locked.pk),
                "founder_id": str(locked.founder_id),
                "investor_id": str(locked.investor_id),
                "startup_id": str(locked.startup_id),
            },
            dedupe_key=f"contract.created:{contract.pk}",
        )
        deals.mark_contracting(locked, contract_id=contract.pk)
    return contract


def _actor_of(actor: Any) -> tuple[str, Any]:
    if actor is None or isinstance(actor, str):
        return "system", None
    from crowdraise.accounts.models import Role

    return ("admin" if actor.role == Role.ADMIN else "user"), actor.pk


def _json_safe(payload: dict[str, Any]) -> dict[str, Any]:
    return dict(json.loads(json.dumps(payload, default=str)))


def transition(
    contract_id: UUID,
    event: str,
    *,
    actor: transitions.Actor,
    payload: dict[str, Any] | None = None,
    expected_status_version: int | None = None,
) -> Contract:
    """The only function that changes `Contract.status` (CNTR-F02). Runs in one transaction (joins an outer one)."""
    payload = _json_safe(payload or {})
    if event not in transitions.EVENTS:
        raise DomainError("unknown_event", f"Unknown contract event {event}.", 422)
    with transaction.atomic():
        contract = Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first()
        if contract is None:
            raise DomainError("not_found", "Not found.", 404)
        if expected_status_version is not None and expected_status_version != contract.status_version:
            raise VersionConflict(contract.status_version)
        from_status = contract.status
        rule = transitions.TABLE.get((from_status, event))
        if rule is None:
            raise DomainError(
                "illegal_transition",
                f"A contract in {from_status} cannot take the event {event}.",
                409,
                {"from": from_status, "event": event},
            )
        missing = transitions.invalid_payload_keys(event, payload)
        if missing:
            raise DomainError(
                "invalid_transition_payload",
                "The transition payload is incomplete or invalid.",
                422,
                {"event": event, "missing": missing},
            )
        now = timezone.now()
        ctx = transitions.GuardContext(contract, event, actor, payload, now, from_status)
        for guard in (*guards.BUILTIN.get(event, []), *transitions.REGISTRY.guards.get(event, [])):
            guard(ctx)
        to_status = rule.to if isinstance(rule.to, str) else rule.to(ctx)
        new_version = contract.status_version + 1
        updated = Contract.objects.filter(pk=contract.pk, status_version=contract.status_version).update(
            status=to_status, status_version=F("status_version") + 1, updated_at=now
        )
        if updated != 1:
            raise RuntimeError("contract status_version changed under the row lock")
        contract.status, contract.status_version, contract.updated_at = to_status, new_version, now
        for hook in transitions.REGISTRY.enter_hooks.get(to_status, []):
            hook(ctx)
        if from_status == c.ACTIVE and to_status != c.ACTIVE and event != "terminated_mutual":
            from crowdraise.contracts.termination import cancel_pending

            cancel_pending(contract.pk, changed_at=now)
        reason = str(payload.get("reason", ""))
        ContractTransition.objects.create(
            contract=contract,
            from_status=from_status,
            to_status=to_status,
            event=event,
            actor_kind=actor.kind,
            actor_id=actor.user_id,
            reason=reason,
            status_version=new_version,
        )
        audit_actor = User.objects.get(pk=actor.user_id) if actor.user_id else None
        audit.record(
            actor=audit_actor,
            action="contract.transition",
            target_type="contract",
            target_id=contract.pk,
            data={
                "from": from_status,
                "to": to_status,
                "event": event,
                "status_version": new_version,
                "actor_kind": actor.kind,
            },
            reason=reason or None,
        )
        dedupe = f"contract:{contract.pk}:sv{new_version}"
        events.emit(
            "contract.state_changed",
            {
                "contract_id": str(contract.pk),
                "startup_id": str(contract.startup_id),
                "deal_id": str(contract.deal_id),
                "from": from_status,
                "to": to_status,
                "event": event,
                "status_version": new_version,
                "actor_kind": actor.kind,
                "actor_id": str(actor.user_id) if actor.user_id else None,
                "on_hold": contract.on_hold,
                "payload": (
                    {key: value for key, value in payload.items() if key != "reason"}
                    if event in ("terminated_admin", "terminated_mutual", "cancel")
                    else payload
                ),
            },
            dedupe_key=dedupe,
        )
        if event == "envelope_completed" and contract.deal.status == DealStatus.CONTRACTING:
            deals.mark_contracted(contract.deal)
        publish_contract_state(contract)
        for party_id in (contract.founder_id, contract.investor_id):
            notify(
                party_id,
                "contract.state_changed",
                body=f"Contract update: {transitions.EVENT_LABELS[event]}.",
                payload={"contract_id": str(contract.pk), "status": to_status, "status_version": new_version},
                path=f"/contracts/{contract.pk}",
                dedupe_key=dedupe,
            )
    return contract


def cooling_off_open(contract: Contract, now: Any = None) -> bool:
    """True while the contract is in COOLING_OFF and the period has not run out (used by CNTR-F05)."""
    now = now or timezone.now()
    return (
        contract.status == c.COOLING_OFF
        and contract.cooling_off_ends_at is not None
        and now < contract.cooling_off_ends_at
    )
