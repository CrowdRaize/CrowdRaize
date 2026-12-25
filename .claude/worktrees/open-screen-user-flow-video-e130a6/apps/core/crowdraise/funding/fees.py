"""Platform fee rates and arithmetic (FUND-F04 calculators, FUND-F06 frozen per-contract rates, FUND-A4).

Rates live in `ContractFeeTerms`, not in CNTR's immutable `terms_snapshot`. A contract's rates are the ones in its
own terms (`terms_snapshot["fees"]`, copied from the confirmed deal summary, which the signed document shows), and
the live platform settings for a contract without them. They are frozen when the contract is sent for signature.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise import ledger
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.funding.models import ContractFeeTerms, FundingPhase
from crowdraise.platform import money, settings_service

logger = logging.getLogger(__name__)

INVESTOR_KINDS = ("payment_in", "return_reversal")  # net of ACH returns (FUND-F07)
REFUND_KINDS = ("refund",)  # FUND-F09
FOUNDER_KINDS = ("release",)  # MILE-F05; reversals count under the kind they reverse


@dataclass(frozen=True)
class FeeRates:
    investor_pct: Decimal
    founder_pct: Decimal
    frozen: bool


@dataclass(frozen=True)
class CollectedFees:
    investor_minor: int
    founder_minor: int
    investor_refunded_minor: int


def _pct(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def live_rates() -> tuple[Decimal, Decimal]:
    return (
        _pct(settings_service.get("platform_fee_investor_pct")),
        _pct(settings_service.get("platform_fee_founder_pct")),
    )


def contract_rates(contract: Contract) -> tuple[Decimal, Decimal]:
    """The contract's agreed rates (`terms_snapshot["fees"]`), else the live settings."""
    agreed = (contract.terms_snapshot or {}).get("fees") or {}
    investor, founder = live_rates()
    try:
        if agreed.get("investor_pct") not in (None, ""):
            investor = _pct(agreed["investor_pct"])
        if agreed.get("founder_pct") not in (None, ""):
            founder = _pct(agreed["founder_pct"])
    except (ArithmeticError, ValueError):
        logger.warning("fees.snapshot_rates_unreadable", extra={"contract_id": str(contract.pk)})
    return investor, founder


def _row(contract: Contract) -> ContractFeeTerms:
    """The contract's row, created unfrozen with its rates when missing (safe under concurrent callers)."""
    found = ContractFeeTerms.objects.filter(contract_id=contract.pk).first()
    if found is not None:
        return found
    investor, founder = contract_rates(contract)
    try:
        with transaction.atomic():
            return ContractFeeTerms.objects.create(contract=contract, investor_pct=investor, founder_pct=founder)
    except IntegrityError:
        return ContractFeeTerms.objects.get(contract_id=contract.pk)


def ensure_terms(contract: Contract) -> ContractFeeTerms:
    """`contract.created`: the unfrozen row (idempotent)."""
    return _row(contract)


def freeze(contract: Contract) -> ContractFeeTerms:
    """Fix the contract's rates (send-for-signature). A frozen row is returned unchanged."""
    with transaction.atomic():
        _row(contract)
        row = ContractFeeTerms.objects.select_for_update().get(contract_id=contract.pk)
        if row.frozen_at is not None:
            return row
        row.investor_pct, row.founder_pct = contract_rates(contract)
        row.frozen_at = timezone.now()
        row.save(update_fields=["investor_pct", "founder_pct", "frozen_at", "updated_at"])
        audit.record(
            actor=None,
            action="fees.frozen",
            target_type="contract",
            target_id=contract.pk,
            data={"investor_pct": f"{row.investor_pct:.2f}", "founder_pct": f"{row.founder_pct:.2f}"},
        )
    return row


def rates_for(contract: Contract) -> FeeRates:
    """Frozen rates when frozen. A contract past DRAFT/PENDING_SIGNATURES with no frozen row (created before
    FUND-F06) is frozen now. Otherwise the contract's current rates, refreshed into the unfrozen row."""
    row = _row(contract)
    if row.frozen_at is None and contract.status not in (cc.DRAFT,):
        row = freeze(contract)
    if row.frozen_at is not None:
        return FeeRates(row.investor_pct, row.founder_pct, True)
    investor, founder = contract_rates(contract)
    if (row.investor_pct, row.founder_pct) != (investor, founder):
        ContractFeeTerms.objects.filter(pk=row.pk, frozen_at__isnull=True).update(
            investor_pct=investor, founder_pct=founder, updated_at=timezone.now()
        )
    return FeeRates(investor, founder, False)


def _check_amount(amount_minor: int) -> None:
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) or amount_minor <= 0:
        raise ValueError("amount_minor must be a positive int")


def fee_at(amount_minor: int, pct: Decimal) -> int:
    """`pct` % of one payment or release, half up, never negative or above the amount (pure)."""
    _check_amount(amount_minor)
    return max(0, min(money.percent_of(amount_minor, pct), amount_minor))


def investor_fee(amount_minor: int, contract: Contract) -> int:
    """The investor's fee on one payment of `amount_minor` (module rule 16)."""
    return fee_at(amount_minor, rates_for(contract).investor_pct)


def founder_fee(amount_minor: int, contract: Contract) -> int:
    """The founder's fee on one milestone release of `amount_minor` (A-09, A-19)."""
    return fee_at(amount_minor, rates_for(contract).founder_pct)


def investor_fee_refund(phase: FundingPhase, refunded_amount_minor: int) -> int:
    """The investor fee returned with a refund of `refunded_amount_minor` of `phase` (rule 17, D-39).

    Proportional, half up, capped at what is left; the refund that finishes the phase returns exactly the rest, so
    the fee refunds of a phase add up to the fee paid.
    """
    _check_amount(refunded_amount_minor)
    remaining_amount = phase.amount_minor - phase.refunded_minor
    if refunded_amount_minor > remaining_amount:
        raise ValueError("refund exceeds the unrefunded part of the phase")
    remaining_fee = max(0, phase.investor_fee_minor - phase.fee_refunded_minor)
    if refunded_amount_minor == remaining_amount:
        return remaining_fee
    share = (Decimal(phase.investor_fee_minor) * refunded_amount_minor / phase.amount_minor).quantize(
        Decimal(1), rounding=ROUND_HALF_UP
    )
    return min(int(share), remaining_fee)


def snapshot(contract: Contract) -> dict[str, Any]:
    """The fee fields other modules' serializers show (OQ-FE-82 names)."""
    rates = rates_for(contract)
    return {
        "platform_fee_investor_pct": f"{rates.investor_pct:.2f}",
        "platform_fee_founder_pct": f"{rates.founder_pct:.2f}",
        "frozen": rates.frozen,
    }


def _plan(
    amount_minor: int,
    rates: tuple[Decimal, Decimal],
    phase_amounts: Sequence[int] | None,
    release_amounts: Sequence[int] | None,
) -> dict[str, Any]:
    investor_pct, founder_pct = rates
    phases = [
        {"seq": i, "amount_minor": a, "fee_minor": fee_at(a, investor_pct)}
        for i, a in enumerate(phase_amounts or [amount_minor], start=1)
    ]
    releases = []
    for i, a in enumerate(release_amounts or [], start=1):
        fee = fee_at(a, founder_pct)
        releases.append({"seq": i, "release_amount_minor": a, "fee_minor": fee, "net_to_founder_minor": a - fee})
    return {
        "platform_fee_investor_pct": f"{investor_pct:.2f}",
        "platform_fee_founder_pct": f"{founder_pct:.2f}",
        "per_phase": phases,
        "per_milestone": releases,
        "investor_fees_minor": sum(p["fee_minor"] for p in phases),
        "founder_fees_minor": sum(r["fee_minor"] for r in releases),
    }


def preview(
    amount_minor: int, *, phase_amounts: Sequence[int] | None = None, release_amounts: Sequence[int] | None = None
) -> dict[str, Any]:
    """Fees for a deal with no contract yet, at the live rates: half up per phase and per release. No writes.

    Without `phase_amounts` the whole amount is one payment.
    """
    _check_amount(amount_minor)
    return _plan(amount_minor, live_rates(), phase_amounts, release_amounts)


def collected(contract: Contract) -> CollectedFees:
    """Fees actually taken for `contract`, from the `platform_fees` postings (never a stored counter), one query."""
    totals: dict[str, int] = {}
    for _cid, kind, _day, amount, _currency in ledger.sum_postings_grouped([contract.pk], account_kind="platform_fees"):
        totals[kind] = totals.get(kind, 0) + amount
    return CollectedFees(
        investor_minor=sum(totals.get(k, 0) for k in INVESTOR_KINDS),
        founder_minor=sum(totals.get(k, 0) for k in FOUNDER_KINDS),
        investor_refunded_minor=-sum(totals.get(k, 0) for k in REFUND_KINDS),
    )
