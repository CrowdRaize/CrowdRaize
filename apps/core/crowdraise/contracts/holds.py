"""Source-specific contract holds, history, and suspension handling."""

from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as c
from crowdraise.contracts.models import Contract, ContractHold, ContractTransition
from crowdraise.contracts.realtime import publish_contract_state
from crowdraise.contracts.transitions import Actor, GuardContext
from crowdraise.events.models import OutboxEvent
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError


def _lock(contract: Contract | UUID) -> Contract:
    pk = contract.pk if isinstance(contract, Contract) else contract
    row = Contract.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    return row


def _active(contract: Contract) -> QuerySet[ContractHold]:
    return ContractHold.objects.filter(contract=contract, cleared_at__isnull=True).order_by("-set_at", "-id")


def _validate_reason(reason: str, minimum: int) -> str:
    reason = reason.strip()
    if not minimum <= len(reason) <= 2000:
        raise DomainError(
            "validation_error",
            "Invalid hold reason.",
            400,
            {"fields": {"reason": [f"Enter {minimum} to 2000 characters."]}},
        )
    return reason


def _mirror(contract: Contract, newest: ContractHold | None) -> None:
    contract.on_hold = newest is not None
    contract.hold_source = newest.source if newest else ""
    contract.hold_reason = newest.reason if newest else ""


def _state(contract: Contract) -> dict[str, Any]:
    return {"on_hold": contract.on_hold, "hold_source": contract.hold_source}


def _record_hold_change(
    contract: Contract,
    *,
    change: str,
    actor: Actor,
    reason: str,
    detail: dict[str, Any],
    extra: dict[str, Any],
    before: dict[str, Any] | None = None,
) -> None:
    contract.status_version += 1
    contract.save(update_fields=["on_hold", "hold_source", "hold_reason", "status_version", "updated_at"])
    event = f"hold_{change}"
    ContractTransition.objects.create(
        contract=contract,
        from_status=contract.status,
        to_status=contract.status,
        event=event,
        actor_kind=actor.kind,
        actor_id=actor.user_id,
        detail=detail,
        status_version=contract.status_version,
    )
    audit_actor = User.objects.get(pk=actor.user_id) if actor.user_id else None
    audit.record(
        actor=audit_actor,
        action=f"contract.{event}",
        target_type="contract",
        target_id=contract.pk,
        data={"status_version": contract.status_version, **detail},
        reason=reason,
        before=before,
        after=_state(contract) if before is not None else None,
    )
    if change == "set":
        message = (
            "Your contract is under admin review. While on hold, signing, releases, payouts "
            "and automatic steps are paused."
        )
        event_type = "contract.held"
    else:
        event_type = "contract.cleared"
        message = (
            "Admin review finished for one hold on your contract. Other holds still apply."
            if contract.on_hold
            else "Admin review finished on your contract. Automatic steps can continue."
        )
    key = f"{event_type}:{contract.pk}:sv{contract.status_version}"
    events.emit(
        event_type,
        {"contract_id": str(contract.pk), "status_version": contract.status_version, **extra},
        dedupe_key=key,
    )
    publish_contract_state(contract)
    for party_id in (contract.founder_id, contract.investor_id):
        notify(party_id, event_type, body=message, path=f"/contracts/{contract.pk}", dedupe_key=key)


@transaction.atomic
def set_hold(contract: Contract | UUID, source: str, reason: str, actor: Actor) -> Contract:
    if source not in c.HOLD_SOURCES:
        raise ValueError(f"Unknown hold source {source!r}.")
    if actor.kind not in ("system", "admin") or (source == "admin" and actor.kind != "admin"):
        raise DomainError("forbidden_role", "This actor cannot place the hold.", 403)
    contract = _lock(contract)
    if contract.status in c.TERMINAL:
        raise DomainError(
            "illegal_transition", "The contract has ended.", 409, {"from": contract.status, "event": "hold_set"}
        )
    if _active(contract).filter(source=source).exists():
        return contract
    reason = _validate_reason(reason, 1)
    hold = ContractHold.objects.create(
        contract=contract,
        source=source,
        reason=reason,
        set_by_kind=actor.kind,
        set_by_id=actor.user_id,
        set_at=timezone.now(),
    )
    _mirror(contract, hold)
    _record_hold_change(
        contract, change="set", actor=actor, reason=reason, detail={"source": source}, extra={"source": source}
    )
    return contract


@transaction.atomic
def clear_hold(contract: Contract | UUID, actor: Actor, reason: str, *, source: str | None = None) -> Contract:
    if actor.kind != "admin":
        raise DomainError("forbidden_role", "Only an admin may clear a hold.", 403)
    if source is not None and source not in c.HOLD_SOURCES:
        raise ValueError(f"Unknown hold source {source!r}.")
    reason = _validate_reason(reason, 10)
    contract = _lock(contract)
    active = _active(contract)
    selected = active if source is None else active.filter(source=source)
    cleared_sources = list(selected.order_by("source").values_list("source", flat=True))
    if not cleared_sources:
        return contract
    before = _state(contract)
    now = timezone.now()
    selected.update(cleared_at=now, cleared_by_id=actor.user_id, clear_reason=reason, updated_at=now)
    remaining = list(active)
    _mirror(contract, remaining[0] if remaining else None)
    _record_hold_change(
        contract,
        change="cleared",
        actor=actor,
        reason=reason,
        before=before,
        detail={"source": cleared_sources, "remaining": len(remaining)},
        extra={"sources": cleared_sources, "on_hold": contract.on_hold},
    )
    return contract


def clear_terminal_holds(ctx: GuardContext) -> None:
    contract = ctx.contract
    _active(contract).update(cleared_at=ctx.now, cleared_by_id=None, clear_reason="contract_ended", updated_at=ctx.now)
    if contract.on_hold or contract.hold_source or contract.hold_reason:
        _mirror(contract, None)
        contract.save(update_fields=["on_hold", "hold_source", "hold_reason"])


def _freeze(contract_id: UUID) -> None:
    try:
        set_hold(contract_id, "suspension", "account_suspended", Actor.system("suspension"))
    except DomainError as exc:
        # An end or deletion can race the candidate query. All other failures must retry.
        if exc.code not in ("not_found", "illegal_transition"):
            raise


@events.subscribe("user.status_changed")
def freeze_suspended_party(event: OutboxEvent) -> None:
    if event.payload.get("to") != UserStatus.SUSPENDED:
        return
    user_id = event.payload["user_id"]
    contracts = Contract.objects.filter(Q(founder_id=user_id) | Q(investor_id=user_id)).exclude(status__in=c.TERMINAL)
    for contract_id in contracts.values_list("pk", flat=True).iterator():
        _freeze(contract_id)


@events.subscribe("contract.created")
def freeze_new_contract(event: OutboxEvent) -> None:
    contract_id = UUID(event.payload["contract_id"])
    suspended = Q(founder__status=UserStatus.SUSPENDED) | Q(investor__status=UserStatus.SUSPENDED)
    if Contract.objects.filter(suspended, pk=contract_id).exclude(status__in=c.TERMINAL).exists():
        _freeze(contract_id)
