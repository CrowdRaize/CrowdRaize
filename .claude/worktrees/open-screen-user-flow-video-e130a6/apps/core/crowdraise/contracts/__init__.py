"""Contracts (CNTR): the Contract record every later module hangs off. Import-safe before the app registry is ready.

contracts.for_participant(user, contract_id, *, allow_admin=True) -> Contract   # 404 for everyone else
contracts.party_of(user, contract) -> "founder" | "investor" | None
contracts.counterpart(user, contract) -> User
contracts.create_from_deal(deal, *, actor) -> Contract
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from crowdraise.contracts.release_errors import ReleaseNotAuthorized

if TYPE_CHECKING:
    from uuid import UUID

    from crowdraise.accounts.models import User
    from crowdraise.contracts.models import Contract
    from crowdraise.contracts.releases import IssuedAuthorization
    from crowdraise.contracts.transitions import Actor
    from crowdraise.deals.models import Deal

__all__ = ["counterpart", "create_from_deal", "for_participant", "party_of"]


def for_participant(user: "User", contract_id: Any, *, allow_admin: bool = True) -> "Contract":
    from crowdraise.contracts import selectors

    return selectors.for_participant(user, contract_id, allow_admin=allow_admin)


def party_of(user: "User", contract: "Contract") -> str | None:
    from crowdraise.contracts import selectors

    return selectors.party_of(user, contract)


def counterpart(user: "User", contract: "Contract") -> "User":
    from crowdraise.contracts import selectors

    return selectors.counterpart(user, contract)


def create_from_deal(deal: "Deal", *, actor: Any) -> "Contract":
    from crowdraise.contracts import services

    return services.create_from_deal(deal, actor=actor)


def _zero(contract: "Contract") -> int:
    return 0


_balance: Callable[["Contract"], int] = _zero


def register_held_balance_provider(fn: Callable[["Contract"], int]) -> None:
    global _balance
    _balance = fn


def held_balance(contract: "Contract") -> int:
    return _balance(contract)


__all__ += ["held_balance", "register_held_balance_provider"]


def cancel(contract_id: "UUID", *, actor: "Actor", reason: str) -> "Contract":
    from crowdraise.contracts.termination import cancel as cancel_contract

    return cancel_contract(contract_id, actor=actor, reason=reason)


def terminate_by_admin(contract_id: "UUID", *, admin: "User", reason: str) -> "Contract":
    from crowdraise.contracts.termination import terminate_by_admin as terminate

    return terminate(contract_id, admin=admin, reason=reason)


__all__ += ["cancel", "terminate_by_admin"]


def release_blockers(contract: "Contract") -> list[str]:
    from crowdraise.contracts.releases import release_blockers as blockers

    return blockers(contract)


def can_release(contract: "Contract") -> bool:
    return not release_blockers(contract)


def issue_release_authorization(
    contract_id: "UUID",
    milestone_id: "UUID",
    amount_minor: int,
    *,
    actor: "User | Actor | str | None",
    dispute_id: "UUID | None" = None,
) -> "IssuedAuthorization":
    from crowdraise.contracts.releases import issue_release_authorization as issue

    return issue(contract_id, milestone_id, amount_minor, actor=actor, dispute_id=dispute_id)


def consume_release_authorization(
    contract_id: "UUID",
    milestone_id: "UUID",
    amount_minor: int,
    token: str,
    *,
    actor: "User | Actor | str | None",
    dispute_id: "UUID | None" = None,
) -> None:
    from crowdraise.contracts.releases import consume_release_authorization as consume

    consume(contract_id, milestone_id, amount_minor, token, actor=actor, dispute_id=dispute_id)


__all__ += [
    "ReleaseNotAuthorized",
    "can_release",
    "consume_release_authorization",
    "issue_release_authorization",
    "release_blockers",
]


def set_hold(contract: "Contract | UUID", source: str, reason: str, actor: "Actor") -> "Contract":
    from crowdraise.contracts.holds import set_hold as set_contract_hold

    return set_contract_hold(contract, source, reason, actor)


def clear_hold(contract: "Contract | UUID", actor: "Actor", reason: str, *, source: str | None = None) -> "Contract":
    from crowdraise.contracts.holds import clear_hold as clear_contract_hold

    return clear_contract_hold(contract, actor, reason, source=source)


__all__ += ["set_hold", "clear_hold"]


def transition(
    contract_id: Any,
    event: str,
    *,
    actor: "Actor",
    payload: dict[str, Any] | None = None,
    expected_status_version: int | None = None,
) -> "Contract":
    """The only way to change `Contract.status` (CNTR-F02); see `services.transition`. Exported for FUND-F05."""
    from crowdraise.contracts import services

    return services.transition(
        contract_id, event, actor=actor, payload=payload, expected_status_version=expected_status_version
    )


__all__ += ["transition"]


def register_detail_field(name: str, fn: Callable[["Contract"], Any], field: Callable[[], Any]) -> None:
    """MILE-A15: add `{name: fn(contract)}` to every contract detail response; `field()` builds the read-only DRF field
    that documents it in OpenAPI. Called from another app's `AppConfig.ready()`; CNTR never imports that app."""
    from crowdraise.contracts import detail_fields

    detail_fields.register(name, fn, field)


__all__ += ["register_detail_field"]
