"""Single-use release authorizations. The caller manages the ledger transaction."""

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as c
from crowdraise.contracts.models import Contract, ReleaseAuthorization
from crowdraise.contracts.release_errors import ReleaseNotAuthorized
from crowdraise.contracts.transitions import Actor
from crowdraise.disputes import has_open_contract_dispute
from crowdraise.disputes.models import Dispute


@dataclass(frozen=True)
class IssuedAuthorization:
    id: UUID
    token: str = field(repr=False)
    expires_at: datetime


def release_blockers(contract: Contract) -> list[str]:
    reasons = []
    if contract.status != c.ACTIVE:
        reasons.append("not_active")
    if has_open_contract_dispute(contract.pk):
        reasons.append("dispute_open")
    if contract.on_hold:
        reasons.append("on_hold")
    return reasons


def can_release(contract: Contract) -> bool:
    return not release_blockers(contract)


def _require_release(contract: Contract, amount_minor: int, dispute_id: UUID | None) -> None:
    if dispute_id is None:
        reasons = release_blockers(contract)
        if reasons:
            raise ReleaseNotAuthorized(reasons)
        return
    dispute = Dispute.objects.select_for_update(no_key=True).filter(pk=dispute_id, contract=contract).first()
    if dispute is None:
        raise ReleaseNotAuthorized(["dispute_contract_mismatch"])
    reasons = []
    if contract.status != c.DISPUTED:
        reasons.append("not_active")
    if dispute.status != "applying":
        reasons.append("dispute_not_applying")
    if contract.on_hold:
        reasons.append("on_hold")
    if amount_minor > dispute.frozen_amount_minor:
        reasons.append("amount_exceeds_frozen")
    if reasons:
        raise ReleaseNotAuthorized(reasons)


def _lock(contract_id: UUID) -> Contract:
    contract = Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first()
    if contract is None:
        raise ReleaseNotAuthorized(["invalid_or_used_token"])
    return contract


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _record(
    action: str,
    authorization_id: UUID,
    contract_id: UUID,
    milestone_id: UUID,
    amount_minor: int,
    dispute_id: UUID | None,
    actor: User | Actor | str | None,
) -> None:
    if isinstance(actor, Actor):
        actor = User.objects.get(pk=actor.user_id) if actor.user_id else None
    audit.record(
        actor=actor,
        action=action,
        target_type="contract",
        target_id=contract_id,
        data={
            "authorization_id": str(authorization_id),
            "milestone_id": str(milestone_id),
            "amount_minor": amount_minor,
            "dispute_id": str(dispute_id) if dispute_id else None,
        },
    )


@transaction.atomic
def issue_release_authorization(
    contract_id: UUID,
    milestone_id: UUID,
    amount_minor: int,
    *,
    actor: User | Actor | str | None,
    dispute_id: UUID | None = None,
) -> IssuedAuthorization:
    if type(amount_minor) is not int or not 0 < amount_minor < 2**63 or not isinstance(milestone_id, UUID):
        raise ValueError("Expected a positive amount in minor units and a milestone UUID.")
    contract = _lock(contract_id)
    _require_release(contract, amount_minor, dispute_id)
    now = timezone.now()
    expires_at = now + c.RELEASE_AUTHORIZATION_TTL
    prior = ReleaseAuthorization.objects.filter(
        contract=contract,
        milestone_id=milestone_id,
        consumed_at__isnull=True,
        revoked_at__isnull=True,
        expires_at__gt=now,
    )
    prior = prior.filter(dispute_id=dispute_id) if dispute_id is not None else prior.filter(dispute__isnull=True)
    prior.update(revoked_at=now, updated_at=now)
    token = secrets.token_urlsafe(32)
    row = ReleaseAuthorization.objects.create(
        contract=contract,
        milestone_id=milestone_id,
        dispute_id=dispute_id,
        amount_minor=amount_minor,
        currency=contract.currency,
        token_hash=_hash(token),
        issued_at=now,
        expires_at=expires_at,
    )
    _record("release.authorization_issued", row.pk, contract_id, milestone_id, amount_minor, dispute_id, actor)
    return IssuedAuthorization(row.pk, token, expires_at)


def consume_release_authorization(
    contract_id: UUID,
    milestone_id: UUID,
    amount_minor: int,
    token: str,
    *,
    actor: User | Actor | str | None,
    dispute_id: UUID | None = None,
) -> None:
    if not connection.in_atomic_block:
        raise RuntimeError("Release authorization consumption requires transaction.atomic().")
    if type(amount_minor) is not int or not 0 < amount_minor < 2**63 or not isinstance(milestone_id, UUID):
        raise ReleaseNotAuthorized(["invalid_or_used_token"])
    with transaction.atomic():
        contract = _lock(contract_id)
        _require_release(contract, amount_minor, dispute_id)
        now = timezone.now()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE contracts_releaseauthorization
                SET consumed_at = %s, updated_at = %s
                WHERE token_hash = %s AND contract_id = %s AND milestone_id = %s
                  AND amount_minor = %s AND dispute_id IS NOT DISTINCT FROM %s
                  AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at > %s
                RETURNING id
                """,
                [now, now, _hash(token), contract_id, milestone_id, amount_minor, dispute_id, now],
            )
            result = cursor.fetchone()
        if result is None:
            raise ReleaseNotAuthorized(["invalid_or_used_token"])
        _record("release.authorization_consumed", result[0], contract_id, milestone_id, amount_minor, dispute_id, actor)
