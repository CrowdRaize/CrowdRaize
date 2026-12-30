"""Mutual termination, admin termination and expiry (CNTR-F06)."""

import logging
from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as c
from crowdraise.contracts import selectors, services
from crowdraise.contracts.models import Contract, TerminationRequest
from crowdraise.contracts.transitions import Actor
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)
PENDING = "pending"


def _locked_party(contract_id: UUID, user: User) -> Contract:
    contract = (
        Contract.objects.select_for_update(no_key=True)
        .filter(Q(founder=user) | Q(investor=user), pk=contract_id)
        .first()
    )
    if contract is None:
        raise DomainError("not_found", "Not found.", 404)
    return contract


def _require_active(contract: Contract) -> None:
    if contract.status != c.ACTIVE:
        raise DomainError("illegal_transition", "Mutual termination requires an active contract.", 409)
    if contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)


def _reason(reason: str) -> str:
    reason = reason.strip()
    if not 10 <= len(reason) <= 2000:
        raise DomainError(
            "validation_error", "Invalid reason.", 400, {"fields": {"reason": ["Enter 10 to 2000 characters."]}}
        )
    return reason


@transaction.atomic
def request_termination(contract_id: UUID, *, user: User, reason: str) -> TerminationRequest:
    reason = _reason(reason)
    contract = _locked_party(contract_id, user)
    _require_active(contract)
    pending = TerminationRequest.objects.filter(contract=contract, status=PENDING).first()
    if pending:
        raise DomainError("termination_request_exists", "A request is pending.", 409, {"request_id": str(pending.pk)})
    role = selectors.party_of(user, contract)
    now = timezone.now()
    request = TerminationRequest.objects.create(
        contract=contract,
        requested_by=user,
        reason=reason,
        expires_at=now + timedelta(days=7),
        founder_agreed_at=now if role == "founder" else None,
        investor_agreed_at=now if role == "investor" else None,
    )
    audit.record(
        actor=user,
        action="contract.termination_requested",
        target_type="contract",
        target_id=contract_id,
        data={"termination_request_id": str(request.pk)},
        reason=reason,
    )
    other = contract.investor_id if role == "founder" else contract.founder_id
    notify(
        other,
        "contract.termination_requested",
        body=f"The {role} asked to terminate this contract. You have 7 days to agree.",
        path=f"/contracts/{contract_id}",
        dedupe_key=f"termination.requested:{request.pk}",
    )
    return request


@transaction.atomic
def agree_termination(contract_id: UUID, request_id: UUID, *, user: User) -> Contract:
    contract = _locked_party(contract_id, user)
    request = TerminationRequest.objects.select_for_update().filter(pk=request_id, contract=contract).first()
    if request is None:
        raise DomainError("not_found", "Not found.", 404)
    if request.requested_by_id == user.pk:
        raise DomainError("cannot_agree_own_request", "The other party must agree.", 409)
    now = timezone.now()
    if request.ended_reason == "expired" or (request.status == PENDING and request.expires_at <= now):
        raise DomainError("termination_request_expired", "The request expired.", 409)
    if request.status != PENDING:
        raise DomainError("termination_request_closed", "The request is closed.", 409)
    _require_active(contract)
    if contract.founder_id == user.pk:
        request.founder_agreed_at = now
    else:
        request.investor_agreed_at = now
    result = services.transition(
        contract_id,
        "terminated_mutual",
        actor=Actor.user(user),
        payload={"termination_request_id": str(request_id), "refund": "remaining", "reason": request.reason},
    )
    request.status = request.ended_reason = "executed"
    request.save(update_fields=["founder_agreed_at", "investor_agreed_at", "status", "ended_reason", "updated_at"])
    return result


@transaction.atomic
def terminate_by_admin(contract_id: UUID, *, admin: User, reason: str) -> Contract:
    if "contracts" not in selectors.admin_areas(admin):
        raise DomainError("not_found", "Not found.", 404)
    reason = _reason(reason)
    contract = Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first()
    if contract is None:
        raise DomainError("not_found", "Not found.", 404)
    refund = "none" if contract.status in (c.DRAFT, c.PENDING_SIGNATURES) else "remaining"
    result = services.transition(
        contract_id, "terminated_admin", actor=Actor.admin(admin), payload={"reason": reason, "refund": refund}
    )
    audit.record(
        actor=admin,
        action="contract.terminated_admin",
        target_type="contract",
        target_id=contract_id,
        before={"status": contract.status},
        after={"status": result.status},
        reason=reason,
    )
    return result


def cancel(contract_id: UUID, *, actor: Actor, reason: str) -> Contract:
    return services.transition(contract_id, "cancel", actor=actor, payload={"reason": reason, "refund": "none"})


def cancel_pending(contract_id: UUID, *, changed_at: datetime) -> None:
    TerminationRequest.objects.filter(contract_id=contract_id, status=PENDING, created_at__lte=changed_at).update(
        status="cancelled", ended_reason="state_changed", updated_at=timezone.now()
    )


def expire() -> int:
    now = timezone.now()
    count = 0
    while True:
        with transaction.atomic():
            due = list(
                TerminationRequest.objects.select_for_update(skip_locked=True)
                .filter(status=PENDING, expires_at__lte=now)
                .order_by("expires_at", "pk")[:100]
            )
            if not due:
                break
            TerminationRequest.objects.filter(pk__in=[row.pk for row in due]).update(
                status="cancelled", ended_reason="expired", updated_at=now
            )
            for row in due:
                notify(
                    row.requested_by_id,
                    "contract.termination_expired",
                    body="Your termination request expired because the other party did not agree within 7 days.",
                    path=f"/contracts/{row.contract_id}",
                    dedupe_key=f"termination.expired:{row.pk}",
                )
            count += len(due)
    logger.info("contract.termination_expired", extra={"count": count})
    return count
