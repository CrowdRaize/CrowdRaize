"""Built-in transition guards (CNTR-F02 rule 5). Extra guards are added with `transitions.register_guard`."""

from collections.abc import Callable

from crowdraise.accounts.models import User
from crowdraise.contracts.transitions import REGISTRY, GuardContext
from crowdraise.platform.errors import DomainError


def _send_for_signature(ctx: GuardContext) -> None:
    from crowdraise.onboarding import eligibility

    if ctx.payload.get("both_approved") is not True:
        raise DomainError("draft_not_approved", "Both parties must approve the draft first.", 409)
    if ctx.payload.get("numeric_verification_passed") is not True:
        raise DomainError("numeric_verification_failed", "The draft's numbers do not match the agreed terms.", 409)
    if ctx.contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)
    investor = User.objects.get(pk=ctx.contract.investor_id)
    eligibility.require_accreditation_check(investor)


def _cooling_off_elapsed(ctx: GuardContext) -> None:
    contract = ctx.contract
    if contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)
    if contract.cooling_off_ends_at is None or ctx.now < contract.cooling_off_ends_at:
        raise DomainError("cooling_off_not_elapsed", "The cooling-off period has not ended.", 409)
    if any(check(contract) for check in REGISTRY.open_dispute_checks):
        raise DomainError("dispute_open", "A dispute is open on this contract.", 409)


def _completed(ctx: GuardContext) -> None:
    end = ctx.contract.term_end_date
    if end is None or ctx.now.date() < end:
        raise DomainError("term_not_ended", "The contract term has not ended.", 409)


def _require_actor(*kinds: str) -> Callable[[GuardContext], None]:
    def guard(ctx: GuardContext) -> None:
        if ctx.actor.kind not in kinds:
            raise DomainError("forbidden_role", "You can't do this on a contract.", 403)

    return guard


BUILTIN: dict[str, list[Callable[[GuardContext], None]]] = {
    "send_for_signature": [_send_for_signature],
    "cooling_off_elapsed": [_cooling_off_elapsed],
    "completed": [_completed],
    "dispute_resolved_continue": [_require_actor("admin", "system")],
    "dispute_resolved_terminate": [_require_actor("admin", "system")],
    "terminated_admin": [_require_actor("admin")],
    "terminated_mutual": [_require_actor("user")],
}
