"""Read access to contracts: who may see one (CNTR-F01 rule 7)."""

import logging
import re
import uuid
from typing import Any

from django.db.models import Q, QuerySet

from crowdraise.accounts.models import Role, User
from crowdraise.auth.models import effective_permissions
from crowdraise.auth.permissions import admin_profile_of
from crowdraise.contracts import constants as c
from crowdraise.contracts.models import Contract
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)


def _not_found() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def admin_areas(user: User) -> set[str]:
    """The contract-related permission areas this admin holds (empty for everyone else)."""
    profile = admin_profile_of(user)
    if profile is None or profile.deactivated_at is not None:
        return set()
    return effective_permissions(profile) & set(c.ADMIN_AREAS)


def party_of(user: User, contract: Contract) -> str | None:
    if user.pk == contract.founder_id:
        return "founder"
    if user.pk == contract.investor_id:
        return "investor"
    return None


def counterpart(user: User, contract: Contract) -> User:
    party = party_of(user, contract)
    if party is None:
        raise ValueError("user is not a party to this contract")
    return contract.investor if party == "founder" else contract.founder


def for_participant(user: User, contract_id: Any, *, allow_admin: bool = True) -> Contract:
    """The contract when `user` is one of its parties (or an admin with contracts/disputes); else 404."""
    try:
        pk = contract_id if isinstance(contract_id, uuid.UUID) else uuid.UUID(str(contract_id))
    except ValueError:
        raise _not_found() from None
    contract = Contract.objects.select_related("startup", "founder", "investor").filter(pk=pk).first()
    if contract is None:
        raise _not_found()
    if party_of(user, contract) is not None:
        return contract
    if allow_admin and admin_areas(user):
        return contract
    raise _not_found()


def list_for_user(
    user: User,
    *,
    statuses: list[str] | None = None,
    founder_id: uuid.UUID | None = None,
    investor_id: uuid.UUID | None = None,
) -> QuerySet[Contract]:
    qs = Contract.objects.select_related("startup", "founder", "investor")
    if user.role == Role.ADMIN:
        if "contracts" not in admin_areas(user):
            raise DomainError("forbidden_role", "You don't have the contracts permission.", 403)
        if founder_id:
            qs = qs.filter(founder_id=founder_id)
        if investor_id:
            qs = qs.filter(investor_id=investor_id)
    elif user.role in (Role.FOUNDER, Role.INVESTOR):
        qs = qs.filter(Q(founder=user) | Q(investor=user))
    else:
        raise DomainError("forbidden_role", "You don't have access to contracts.", 403)
    if statuses:
        qs = qs.filter(status__in=statuses)
    return qs.order_by("-created_at", "-id")


def authorize_contract_channel(user_id: uuid.UUID, channel: str) -> bool:
    """`contract:{id}` for the two parties and for admins with contracts or disputes."""
    try:
        match = re.fullmatch(r"contract:([0-9a-f-]{36})", channel)
        if match is None:
            return False
        row = Contract.objects.filter(pk=uuid.UUID(match.group(1))).values_list("founder_id", "investor_id").first()
        if row is None:
            return False
        if user_id in row:
            return True
        user = User.objects.filter(pk=user_id).first()
        return user is not None and bool(admin_areas(user))
    except Exception:
        logger.exception("contracts.authorize_channel_failed")
        return False
