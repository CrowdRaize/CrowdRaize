"""Read helpers for a contract's held payment: `from crowdraise.funding import held`."""

from django.db.models import QuerySet

from crowdraise import ledger
from crowdraise.contracts.models import Contract
from crowdraise.funding import constants as c
from crowdraise.funding.models import HeldPayment, UnmatchedPayment
from crowdraise.platform.errors import DomainError


def for_contract(contract: Contract) -> HeldPayment | None:
    return HeldPayment.objects.select_related("ledger_account").filter(contract_id=contract.pk).first()


def require(contract: Contract) -> HeldPayment:
    """The ready held payment, or 409 `held_payment_missing` while it is missing or still being created."""
    held = for_contract(contract)
    if held is None or held.status == c.CREATING or not held.financial_account_id:
        raise DomainError("held_payment_missing", "The held payment for this contract is not ready yet.", status=409)
    return held


def balance(contract: Contract) -> int:
    """Money held for the contract in minor units, from the ledger (0 when the row or account is missing)."""
    held = for_contract(contract)
    if held is None or held.ledger_account is None:
        return 0
    return int(ledger.balance(held.ledger_account))


def transfer_group(contract: Contract) -> str:
    """The processor tag every movement of this contract's money must carry (409 while not ready)."""
    return require(contract).transfer_group


def moved_minor(contract: Contract) -> int:
    """Money of this contract in its financial account: succeeded `in` moves minus succeeded reversals (FUND-F07)."""
    from crowdraise.funding import treasury

    return treasury.moved_minor(contract.pk)


def unmoved_minor(contract: Contract) -> int:
    """Paid phase money still on the platform balance (`in` moves pending or failed)."""
    from crowdraise.funding import treasury

    return treasury.unmoved_minor(contract.pk)


def releasable_minor(contract: Contract) -> int:
    """What MILE-F05 may release and F09 may refund from the financial account: held money already moved into it."""
    return max(0, balance(contract) - unmoved_minor(contract))


def unmatched(status: str = c.UNMATCHED_OPEN) -> QuerySet[UnmatchedPayment]:
    """Unmatched payments with `status`, newest first, with their payment event (ADMN-F09/F14). One query."""
    return UnmatchedPayment.objects.select_related("payment_event").filter(status=status).order_by("-created_at")
