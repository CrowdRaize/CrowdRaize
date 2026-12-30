"""Held payments (FUND-F03) and funding instructions (FUND-F04). CNTR never calls this; FUND reacts to events."""

import logging
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise import events, ledger, payments
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract, ContractHold
from crowdraise.funding import constants as c
from crowdraise.funding import gate, held
from crowdraise.funding.models import FundingPhase, HeldPayment
from crowdraise.notifications import notify
from crowdraise.platform import money, providers
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)


def provider_name() -> str:
    """The `HeldPayment.provider` value for the configured payments provider."""
    return c.PROVIDER_FAKE if providers.modes().get("payments") == "fake" else c.PROVIDER_STRIPE_TREASURY


def ensure_held_payment(contract_id: UUID) -> bool:
    """Create the contract's held payment if it is not there yet. Returns True when this call opened it.

    Safe to repeat: the row is unique per contract and the processor call is keyed `held:{contract_id}`.
    The processor call runs outside any transaction so a slow processor never holds a row lock.
    Raises `ProviderError` (retried by the task) and `Contract.DoesNotExist`.
    """
    with transaction.atomic():
        contract = Contract.objects.select_for_update(no_key=True).get(pk=contract_id)
        held, _ = HeldPayment.objects.get_or_create(
            contract=contract,
            defaults={"status": c.CREATING, "currency": contract.currency, "provider": provider_name()},
        )
        if held.financial_account_id:
            return False
        currency = held.currency

    ref = payments.provider().create_held_payment(
        contract_id=str(contract_id), currency=currency, idempotency_key=f"held:{contract_id}"
    )

    with transaction.atomic():
        held = HeldPayment.objects.select_for_update().get(pk=held.pk)
        if held.financial_account_id:
            return False  # a concurrent run finished first
        held.financial_account_id = ref.financial_account_id
        held.transfer_group = ref.transfer_group
        held.ledger_account = ledger.account("held_payments", ("contract", contract_id), currency)
        held.status = c.OPEN
        held.save(update_fields=["financial_account_id", "transfer_group", "ledger_account", "status", "updated_at"])
        audit.record(
            actor=None,
            action="held_payment.created",
            target_type="contract",
            target_id=contract_id,
            data={"held_payment_id": str(held.pk), "provider": held.provider},
        )
        events.emit(
            "held_payment.created",
            {"contract_id": str(contract_id), "held_payment_id": str(held.pk)},
            dedupe_key=f"held_payment.created:{contract_id}",
        )
    logger.info("held_payment.created", extra={"contract_id": str(contract_id), "held_payment_id": str(held.pk)})
    return True


def close_if_empty(contract_id: UUID) -> bool:
    """Close the held payment of an ended contract when its balance is 0. Returns True when it closed it.

    A non-zero balance leaves it open and logs WARNING `held_payment.close_blocked` (refunds and releases bring it
    to 0 later; FUND-F09 closes it then).
    """
    with transaction.atomic():
        held = (
            HeldPayment.objects.select_for_update(of=("self",))
            .select_related("ledger_account")
            .filter(contract_id=contract_id)
            .first()
        )
        if held is None or held.status == c.CLOSED:
            return False
        balance = ledger.balance(held.ledger_account) if held.ledger_account is not None else 0
        if balance != 0:
            logger.warning(
                "held_payment.close_blocked",
                extra={"contract_id": str(contract_id), "held_payment_id": str(held.pk), "balance_minor": balance},
            )
            return False
        held.status = c.CLOSED
        held.closed_at = timezone.now()
        held.save(update_fields=["status", "closed_at", "updated_at"])
        audit.record(
            actor=None,
            action="held_payment.closed",
            target_type="contract",
            target_id=contract_id,
            data={"held_payment_id": str(held.pk)},
        )
    return True


def backfill() -> int:
    """Create missing held payments for contracts that should have one (worker was down). Returns how many."""
    ids = list(
        Contract.objects.filter(status__in=c.HELD_REQUIRED_STATES)
        .exclude(held_payment__status__in=(c.OPEN, c.CLOSED))
        .values_list("pk", flat=True)
    )
    return sum(1 for contract_id in ids if ensure_held_payment(contract_id))


# --- FUND-F04: funding instructions -------------------------------------------------------------------------------


def _invalid_status(status: str) -> DomainError:
    return DomainError(
        "invalid_status_transition",
        f"Funding instructions can't be issued while this is {status}.",
        409,
        {"status": status},
    )


def _check_investor(contract: Contract) -> None:
    """403 `country_*`/`state_required`/`accreditation_required` when the investor may not fund (rules 6, 18)."""
    from crowdraise.onboarding import eligibility
    from crowdraise.onboarding.accreditation import service as accreditation

    eligibility.assert_financial_eligible(contract.investor)
    accreditation.assert_current(contract.investor)


def only_return_hold(contract: Contract) -> bool:
    """True when the contract is past funding (COOLING_OFF) and its only active holds are the ACH-return hold FUND set
    (FUND-F07). The investor may then pay the returned phase again; an Admin clears the hold afterwards."""
    if contract.status != cc.COOLING_OFF or not contract.on_hold:
        return False
    holds = set(ContractHold.objects.filter(contract=contract, cleared_at__isnull=True).values_list("source", "reason"))
    return holds == {(c.HOLD_SOURCE, c.RETURN_HOLD_REASON)}


def _repays_return(contract: Contract, phase: FundingPhase) -> bool:
    return phase.status == c.FAILED and phase.failure_kind == "returned" and only_return_hold(contract)


def issue_instructions(phase_id: UUID, *, actor_user: User | None = None, automatic: bool) -> FundingPhase:
    """Give the investor an ACH payment request for one phase (FUND-F04 item 5).

    Reuses a live request that expires more than 5 minutes from now. `automatic=True` (workers) never raises for an
    ineligible investor: the phase stays `scheduled` with `blocked_reason`. Every other problem raises DomainError.
    """
    gate.assert_enabled()
    with transaction.atomic():
        phase = (
            FundingPhase.objects.select_for_update(no_key=True).select_related("contract__investor").get(pk=phase_id)
        )
        contract = phase.contract
        repay = _repays_return(contract, phase)  # module check P04: pay a returned phase again
        if contract.status not in c.FUNDING_STATES and not repay:
            raise _invalid_status(contract.status)
        if contract.on_hold and not repay:
            raise DomainError("contract_on_hold", "This contract is on hold.", 409)
        hp = held.require(contract)
        now = timezone.now()
        if phase.status not in c.ISSUABLE:
            raise _invalid_status(phase.status)
        if phase.status == c.SCHEDULED and phase.opens_at > now:
            raise DomainError(
                "phase_not_open",
                "This payment can't be made yet.",
                409,
                {"opens_at": phase.opens_at.isoformat().replace("+00:00", "Z")},
            )
        if (
            phase.status in c.PAYABLE_WITH_REQUEST
            and phase.request_expires_at is not None
            and phase.request_expires_at > now + timedelta(minutes=c.REQUEST_REUSE_MARGIN_MINUTES)
        ):
            return phase
        try:
            _check_investor(contract)
        except DomainError as exc:
            if not automatic or exc.code not in c.BLOCKED_REASONS:
                raise
            if phase.blocked_reason != exc.code:
                phase.blocked_reason = exc.code
                phase.save(update_fields=["blocked_reason", "updated_at"])
            logger.info(
                "funding.instructions_blocked",
                extra={"contract_id": str(contract.pk), "seq": phase.seq, "reason": exc.code},
            )
            return phase

        provider = payments.provider()
        amount_charged = phase.amount_minor + phase.investor_fee_minor
        cost = 0
        if settings.FUND_PASS_THROUGH_PROCESSING_COSTS:
            cost = provider.estimate_processing_cost(
                amount_minor=amount_charged, currency=phase.currency, method=c.FUNDING_METHOD
            )
        amount_due = amount_charged + cost
        return_url = f"{settings.FRONTEND_BASE_URL}/contracts/{contract.pk}/payment-return?phase={phase.seq}"
        request = provider.create_payment_request(
            amount_minor=amount_due,
            currency=phase.currency,
            method=c.FUNDING_METHOD,
            metadata={
                "kind": "funding",
                "contract_id": str(contract.pk),
                "phase_id": str(phase.pk),
                "seq": str(phase.seq),
                "transfer_group": hp.transfer_group,
                "investor_id": str(contract.investor_id),
                "amount_minor": str(phase.amount_minor),
                "fee_minor": str(phase.investor_fee_minor),
                "cost_minor": str(cost),
            },
            success_url=f"{return_url}&result=success",
            cancel_url=f"{return_url}&result=cancel",
            idempotency_key=f"phase:{phase.pk}:req:{phase.request_count + 1}",
        )
        phase.payment_request_ref = request.id
        phase.checkout_url = request.url
        phase.request_expires_at = request.expires_at
        phase.processing_cost_minor = cost
        phase.request_count += 1
        # FUND-F08: an overdue phase stays overdue (the grace countdown keeps running) while it can still be paid.
        phase.status = c.OVERDUE if phase.status == c.OVERDUE else c.INSTRUCTIONS_SENT
        phase.failure_reason, phase.failure_kind, phase.payment_started_at, phase.blocked_reason = "", None, None, ""
        phase.save(
            update_fields=[
                "payment_request_ref",
                "checkout_url",
                "request_expires_at",
                "processing_cost_minor",
                "request_count",
                "status",
                "failure_reason",
                "failure_kind",
                "payment_started_at",
                "blocked_reason",
                "updated_at",
            ]
        )
        audit.record(
            actor=actor_user,
            action="funding.instructions_issued",
            target_type="funding_phase",
            target_id=phase.pk,
            data={"seq": phase.seq, "request_count": phase.request_count},
        )
        events.emit(
            "phase.instructions_sent",
            {
                "contract_id": str(contract.pk),
                "phase_id": str(phase.pk),
                "seq": phase.seq,
                "request_count": phase.request_count,
            },
            dedupe_key=f"phase.instructions_sent:{phase.pk}:{phase.request_count}",
        )
        body = (
            f"Funding instructions for phase {phase.seq} are ready. "
            f"Pay {money.format(amount_due, phase.currency)} by {phase.due_at.date().isoformat()}. "
            f"Only {money.format(phase.amount_minor, phase.currency)} is held for this contract."
        )
        notify(
            contract.investor_id,
            "phase.funding_instructions",
            body=body,
            payload={"contract_id": str(contract.pk), "phase_id": str(phase.pk), "seq": phase.seq},
            path=f"/contracts/{contract.pk}#payments",
            dedupe_key=f"phase.funding_instructions:{phase.pk}:{phase.request_count}",
        )
    logger.info(
        "funding.phase.issued",
        extra={"contract_id": str(contract.pk), "seq": phase.seq, "request_count": phase.request_count},
    )
    return phase


def open_due_phases() -> int:
    """Issue instructions for every phase that has opened (beat + events). One failure never stops the others.
    Returns how many phases got new instructions."""
    if not gate.enabled():
        return 0
    ids = list(
        FundingPhase.objects.filter(
            status=c.SCHEDULED,
            opens_at__lte=timezone.now(),
            contract__status__in=c.FUNDING_STATES,
            contract__on_hold=False,
        )
        .order_by("opens_at")
        .values_list("pk", flat=True)
    )
    issued = 0
    for phase_id in ids:
        try:
            phase = issue_instructions(phase_id, automatic=True)
        except Exception:
            logger.exception("funding.open_phase_failed", extra={"phase_id": str(phase_id)})
            continue
        issued += phase.status == c.INSTRUCTIONS_SENT
    return issued
