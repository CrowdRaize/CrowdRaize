from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from django.db import transaction
from django.db.models import Q

from crowdraise import contracts
from crowdraise.accounts.models import User
from crowdraise.contracts import constants as c
from crowdraise.contracts import services as lifecycle
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.files import storage
from crowdraise.platform.errors import DomainError

from . import events, registry
from .models import KINDS, OPEN, OUTCOMES, Dispute


def missing() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def invalid(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid dispute.", 400, {"fields": {field: [message]}})


def closed(end: datetime | None) -> DomainError:
    return DomainError(
        "dispute_window_closed",
        "The dispute window is closed.",
        422,
        {"window_ends_at": end.isoformat() if end else None},
    )


def locked(pk: UUID, user: User) -> Contract | None:
    return Contract.objects.select_for_update(no_key=True).filter(Q(founder=user) | Q(investor=user), pk=pk).first()


def resolve_contract(pk: UUID, user: User) -> registry.SubjectContext | None:
    contract = locked(pk, user)
    if contract is None:
        return None
    other = contract.investor_id if user.pk == contract.founder_id else contract.founder_id
    return registry.SubjectContext(
        contract,
        None,
        other,
        contracts.held_balance(contract),
        contract.currency,
        contract.status in (c.ACTIVE, c.COOLING_OFF),
        contract.cooling_off_ends_at if contract.status == c.COOLING_OFF else None,
        True,
    )


def summary(pk: UUID) -> dict[str, str] | None:
    d = Dispute.objects.filter(OPEN, contract_id=pk).first()
    return {"id": str(d.pk), "kind": d.kind, "subject_type": d.subject_type, "status": d.status} if d else None


def check_duplicate(contract: Contract) -> None:
    current = summary(contract.pk)
    if current or contract.status == c.DISPUTED:
        raise DomainError(
            "dispute_already_open",
            "A dispute is already open.",
            409,
            {"dispute_id": current["id"] if current else None},
        )


@transaction.atomic
def raise_(
    *,
    subject_type: str,
    subject_id: UUID,
    raised_by: User,
    reason: str,
    evidence: Sequence[UUID | str] = (),
    kind: str = "standard",
    requested_outcome: str | None = None,
) -> Dispute:
    reason = reason.strip()
    if not 20 <= len(reason) <= 2000:
        raise invalid("reason", "Enter 20 to 2000 characters.")
    if kind not in KINDS:
        raise invalid("kind", "Unknown kind.")
    if requested_outcome is not None and requested_outcome not in OUTCOMES:
        raise invalid("requested_outcome", "Unknown outcome.")
    try:
        ids = [UUID(str(i)) for i in evidence]
    except (ValueError, TypeError) as exc:
        raise invalid("evidence", "Expected document IDs.") from exc
    if len(ids) > 10 or len(set(ids)) != len(ids):
        raise invalid("evidence", "Provide up to ten distinct documents.")
    subject = registry.get(subject_type)
    ctx = subject.resolve(subject_id, raised_by)
    if ctx is None:
        raise missing()
    contract = ctx.contract
    if ctx.freezes_contract:
        if contract is None:
            raise ValueError("A freezing subject requires a contract")
        contract = Contract.objects.select_for_update(no_key=True).get(pk=contract.pk)
        if contract.status in c.TERMINAL:
            raise DomainError("illegal_transition", "Contract has ended.", 409)
        check_duplicate(contract)
    if not ctx.window_open:
        raise closed(ctx.window_ends_at)
    for pk in ids:
        if storage.require_clean(pk, raised_by).owner_id != raised_by.pk:
            raise invalid("evidence", "You must own the evidence.")
    d = Dispute.objects.create(
        subject_type=subject_type,
        subject_id=subject_id,
        contract=contract,
        purchase_id=ctx.purchase_id,
        raised_by=raised_by,
        other_party_id=ctx.other_party_id,
        raised_from_status=contract.status if contract else "",
        kind=kind,
        requested_outcome=requested_outcome,
        reason=reason,
        evidence=list(map(str, ids)),
        frozen_amount_minor=ctx.frozen_amount_minor,
        currency=ctx.currency,
        freezes_contract=ctx.freezes_contract,
    )
    if ctx.freezes_contract and contract:
        lifecycle.transition(
            contract.pk, "dispute_raised", actor=Actor.user(raised_by), payload={"dispute_id": str(d.pk), "kind": kind}
        )
    if subject.freeze:
        subject.freeze(d)
    events.raised(d)
    return d


@transaction.atomic
def withdraw(pk: UUID, user: User, *, reason: str, evidence: Sequence[UUID] = ()) -> Dispute:
    contract = locked(pk, user)
    if contract is None:
        raise missing()
    if contract.investor_id != user.pk:
        raise DomainError("forbidden_role", "Only the investor may withdraw.", 403)
    if contract.status == c.DISPUTED:
        check_duplicate(contract)
    if contract.status not in (c.COOLING_OFF, c.ACTIVE, *c.TERMINAL):
        raise DomainError("illegal_transition", "Withdrawal is unavailable.", 409)
    if not lifecycle.cooling_off_open(contract):
        raise closed(contract.cooling_off_ends_at)
    return raise_(
        subject_type="contract",
        subject_id=pk,
        raised_by=user,
        reason=reason,
        evidence=evidence,
        kind="cooling_off_cancellation",
        requested_outcome="refund",
    )
