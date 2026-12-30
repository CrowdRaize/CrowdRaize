"""Applying a succeeded investor payment to its phase (FUND-F05, extracted in FUND-F07 without behaviour change).

Used by the payment webhook (`funding/webhooks.py`) and by an Admin applying an unmatched payment
(`funding/unmatched.py`). The caller holds the contract and phase locks (contract first) inside one transaction and
has already checked that the money matches the phase.
"""

import logging

from django.db import transaction
from django.utils import timezone

from crowdraise import contracts, events, ledger
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import alerts
from crowdraise.funding import constants as c
from crowdraise.funding.models import FundingPhase, HeldPayment
from crowdraise.funding.services import only_return_hold
from crowdraise.ledger.models import JournalEntry
from crowdraise.notifications import notify
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.webhooks import HandlerResult
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)

WEBHOOK_ACTOR = Actor.webhook("payments")
_DONE = (c.PAID, c.CANCELLED, c.REFUNDED)


def post_payment_in(phase: FundingPhase, held: HeldPayment, provider_event_id: str) -> JournalEntry:
    """FUND-A7: clearing −amount_due; held +phase; fees +fee; processing costs +cost (zero lines omitted)."""
    currency = phase.currency
    assert held.ledger_account is not None  # noqa: S101 - a matched phase always has an open held payment
    lines = [
        (ledger.account("provider_clearing", ("platform", None), currency), -phase.amount_due_minor),
        (held.ledger_account, phase.amount_minor),
    ]
    if phase.investor_fee_minor:
        lines.append((ledger.account("platform_fees", ("platform", None), currency), phase.investor_fee_minor))
    if phase.processing_cost_minor:
        lines.append((ledger.account("processing_costs", ("platform", None), currency), phase.processing_cost_minor))
    entry: JournalEntry = ledger.post(
        "payment_in",
        ("funding_phase", phase.pk),
        lines,
        f"payment_in:{provider_event_id}",
        contract_id=phase.contract_id,
        memo=f"Phase {phase.seq} payment",
    )
    return entry


def transition_event(contract: Contract, phase: FundingPhase) -> str:
    others = FundingPhase.objects.filter(contract=contract).exclude(pk=phase.pk)
    if contract.funding_mode == cc.LUMP_SUM or not others.exists():
        return "lump_sum_paid"
    return "phase_paid" if others.exclude(status__in=_DONE).exists() else "final_phase_paid"


def apply_succeeded(phase: FundingPhase, payment_event: PaymentEvent, charge_id: str) -> HandlerResult:
    """Post `payment_in`, mark the phase paid, move the contract on and tell both parties. A payment for an ended
    contract or a cancelled/refunded phase is recorded as late (module rule 8) and never changes state."""
    contract = Contract.objects.select_for_update(no_key=True).get(pk=phase.contract_id)
    held = HeldPayment.objects.select_for_update().get(contract=contract)
    provider_event_id = payment_event.provider_event_id
    entry = post_payment_in(phase, held, provider_event_id)
    phase.provider_ref = charge_id
    if contract.status in cc.TERMINAL or phase.status in (c.CANCELLED, c.REFUNDED):
        return _late(payment_event, contract, phase, held, entry)

    now = timezone.now()
    phase.status, phase.paid_at = c.PAID, now
    phase.failure_reason, phase.failure_kind, phase.blocked_reason = "", None, ""
    phase.save(
        update_fields=[
            "status",
            "paid_at",
            "provider_ref",
            "failure_reason",
            "failure_kind",
            "blocked_reason",
            "updated_at",
        ]
    )
    transition = transition_event(contract, phase)
    if only_return_hold(contract):
        # A returned phase paid again after the contract moved on (module check P04): the money is back and the
        # contract is already past funding, so there is no transition; an Admin clears the return hold.
        result = "applied_repaid"
        logger.info("funding.return_repaid", extra={"contract_id": str(contract.pk), "seq": phase.seq})
    else:
        result = _move_contract_on(contract, phase, transition, provider_event_id)

    amount_due = money.format(phase.amount_due_minor, phase.currency)
    held_amount = money.format(phase.amount_minor, phase.currency)
    payload = {"contract_id": str(contract.pk), "phase_id": str(phase.pk), "seq": phase.seq}
    path = f"/contracts/{contract.pk}#payments"
    notify(
        contract.investor_id,
        "payment.succeeded",
        body=f"Your payment of {amount_due} for phase {phase.seq} was received. {held_amount} is now held for this "
        "contract.",
        payload=payload,
        path=path,
        dedupe_key=f"payment.succeeded:{provider_event_id}",
    )
    notify(
        contract.founder_id,
        "payment.succeeded",
        body=f"The investor's payment for phase {phase.seq} was received and is held for this contract.",
        payload=payload,
        path=path,
        dedupe_key=f"payment.succeeded:{provider_event_id}",
    )
    audit.record(
        actor=None,
        action="funding.payment_applied",
        target_type="funding_phase",
        target_id=phase.pk,
        data={"journal_entry_id": str(entry.pk), "seq": phase.seq},
    )
    events.emit(
        "phase.paid",
        {**payload, "charge_id": charge_id},
        dedupe_key=f"phase.paid:{phase.pk}:{provider_event_id}",  # per payment: a phase paid again after an ACH return
    )
    events.emit("payment.succeeded", payload, dedupe_key=f"payment.succeeded:{provider_event_id}")
    return HandlerResult(result, True, contract_id=contract.pk, phase_id=phase.pk, entry=entry)


def _move_contract_on(contract: Contract, phase: FundingPhase, transition: str, provider_event_id: str) -> str:
    """CNTR transition for a paid phase; a refusal keeps the money (`applied_no_transition`) and alerts admins."""
    result = "applied"
    try:
        with transaction.atomic():
            contracts.transition(
                contract.pk,
                transition,
                actor=WEBHOOK_ACTOR,
                payload={
                    "phase_id": str(phase.pk),
                    "seq": phase.seq,
                    "phase_seq": phase.seq,
                    "provider_event_id": provider_event_id,
                },
            )
    except DomainError as exc:
        result = "applied_no_transition"
        logger.error(
            "funding.transition_failed",
            extra={"contract_id": str(contract.pk), "seq": phase.seq, "event": transition, "code": exc.code},
        )
        alerts.notify_admins(
            "transfer.failed",
            body=(
                f"A payment for phase {phase.seq} was received, but the contract could not move on ({exc.code}). "
                "The money is recorded; please review the contract."
            ),
            payload={"contract_id": str(contract.pk), "phase_id": str(phase.pk), "code": exc.code},
            path=f"/admin/contracts/{contract.pk}",
            dedupe_key=f"funding.transition_failed:{provider_event_id}",
        )
    return result


def _late(
    payment_event: PaymentEvent,
    contract: Contract,
    phase: FundingPhase,
    held: HeldPayment,
    entry: JournalEntry,
) -> HandlerResult:
    """Module rule 8: money for an ended contract is recorded and refunded (F09); state never changes."""
    phase.save(update_fields=["provider_ref", "updated_at"])
    if held.status == c.CLOSED:
        held.status, held.closed_at = c.OPEN, None
        held.save(update_fields=["status", "closed_at", "updated_at"])
    events.emit(
        "payment.late_received",
        {"payment_event_id": str(payment_event.pk), "contract_id": str(contract.pk), "phase_id": str(phase.pk)},
        dedupe_key=f"payment.late_received:{payment_event.pk}",
    )
    logger.warning("funding.payment_late", extra={"contract_id": str(contract.pk), "seq": phase.seq})
    return HandlerResult("late_accepted", True, contract_id=contract.pk, phase_id=phase.pk, entry=entry)
