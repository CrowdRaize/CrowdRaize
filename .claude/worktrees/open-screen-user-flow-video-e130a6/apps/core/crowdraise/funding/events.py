"""Event handlers of the funding app. Handlers only enqueue or flip local rows; they never call the processor."""

import logging
from uuid import UUID

from django.db import transaction

from crowdraise import events
from crowdraise.contracts import constants as cc
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import constants as c

logger = logging.getLogger(__name__)


@events.subscribe("contract.state_changed")
def open_held_payment(event: OutboxEvent) -> None:
    """Entering AWAITING_FUNDING opens the contract's held payment and creates its phases (in workers; idempotent)."""
    if event.payload.get("to") != cc.AWAITING_FUNDING:
        return
    from crowdraise.funding.tasks import create_held_payment_task, create_phases_task

    contract_id = str(event.payload["contract_id"])
    transaction.on_commit(lambda: create_held_payment_task.delay(contract_id))
    transaction.on_commit(lambda: create_phases_task.delay(contract_id))


def _open_due_phases_soon() -> None:
    from crowdraise.funding.tasks import open_due_phases_task

    transaction.on_commit(lambda: open_due_phases_task.delay())


@events.subscribe("held_payment.created")
def open_phases_after_held_payment(event: OutboxEvent) -> None:
    _open_due_phases_soon()


@events.subscribe("funding.phases_created")
def open_phases_after_creation(event: OutboxEvent) -> None:
    _open_due_phases_soon()


@events.subscribe("accreditation.verified")
def open_phases_after_accreditation(event: OutboxEvent) -> None:
    _open_due_phases_soon()


@events.subscribe("settings.changed")
def open_phases_after_switch(event: OutboxEvent) -> None:
    if event.payload.get("key") == "HELD_PAYMENTS_ENABLED":
        _open_due_phases_soon()


@events.subscribe("contract.state_changed")
def cancel_unpaid_phases(event: OutboxEvent) -> None:
    """TERMINATED cancels unpaid phases; paid ones stay for refunds (FUND-F09)."""
    if event.payload.get("to") != cc.TERMINATED:
        return
    from crowdraise.funding import phases

    phases.cancel_unpaid(UUID(event.payload["contract_id"]))


@events.subscribe("contract.state_changed")
def close_held_payment(event: OutboxEvent) -> None:
    """COMPLETED or TERMINATED closes the held payment once its balance is 0."""
    if event.payload.get("to") not in c.CLOSING_STATES:
        return
    from crowdraise.funding import services

    services.close_if_empty(UUID(event.payload["contract_id"]))


@events.subscribe("contract.created")
def create_fee_terms(event: OutboxEvent) -> None:
    """FUND-F06: every contract gets its fee row (unfrozen, its agreed rates)."""
    from crowdraise.contracts.models import Contract
    from crowdraise.funding import fees

    contract = Contract.objects.filter(pk=UUID(event.payload["contract_id"])).first()
    if contract is not None:
        fees.ensure_terms(contract)


@events.subscribe("contract.state_changed")
def freeze_fee_terms(event: OutboxEvent) -> None:
    """FUND-F06: rates are fixed when the contract is sent for signature (FUND-A4)."""
    if event.payload.get("to") != cc.PENDING_SIGNATURES:
        return
    from crowdraise.contracts.models import Contract
    from crowdraise.funding import fees

    contract = Contract.objects.filter(pk=UUID(event.payload["contract_id"])).first()
    if contract is not None:
        fees.freeze(contract)


@events.subscribe("settings.changed")
def note_fee_rate_change(event: OutboxEvent) -> None:
    """New rates apply to contracts not yet sent for signature; frozen contracts are never recomputed."""
    key = event.payload.get("key")
    if key in ("platform_fee_investor_pct", "platform_fee_founder_pct"):
        logger.info("fees.rates_changed_seen", extra={"key": key})


@events.subscribe("phase.paid")
def move_paid_phase(event: OutboxEvent) -> None:
    """FUND-F07: the paid phase amount moves into the contract's financial account (in a worker)."""
    from crowdraise.funding.tasks import move_to_financial_account_task

    phase_id = str(event.payload["phase_id"])
    transaction.on_commit(lambda: move_to_financial_account_task.delay(phase_id))


@events.subscribe("payment.return_received")
def apply_ach_return(event: OutboxEvent) -> None:
    """FUND-F07, module rule 15: reverse a payment the investor's bank returned after it cleared."""
    from crowdraise.funding import returns

    returns.handle_return(dict(event.payload))


@events.subscribe("payment.event_unapplied")
def park_unmatched_payment(event: OutboxEvent) -> None:
    """FUND-F07, module rule 1: park money that matched no payable phase for Admin review."""
    from crowdraise.funding import unmatched

    unmatched.park(dict(event.payload))


@events.subscribe("contract.cleared")
def resume_phase_timers(event: OutboxEvent) -> None:
    """FUND-F08: after a hold is lifted, no funding default for FUNDING_TIMER_RESUME_HOURS."""
    from crowdraise.funding import deadlines

    deadlines.resume_after_hold(UUID(event.payload["contract_id"]))


_REFUND_REASON_BY_EVENT = {"funding_defaulted": "failed_funding"}


def _termination_refund_reason(payload: dict[str, object]) -> str:
    inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    assert isinstance(inner, dict)  # noqa: S101 - narrowed above
    event = str(payload.get("event") or "")
    if event == "dispute_resolved_terminate":
        return (
            "cooling_off_cancellation"
            if inner.get("dispute_kind") == "cooling_off_cancellation"
            else "dispute_decision"
        )
    return _REFUND_REASON_BY_EVENT.get(event, "termination")


@events.subscribe("contract.state_changed")
def refund_on_termination(event: OutboxEvent) -> None:
    """FUND-F09: a TERMINATED contract refunds everything still held, unless CNTR said `refund="none"`."""
    payload = dict(event.payload)
    if payload.get("to") != cc.TERMINATED:
        return
    inner = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    if isinstance(inner, dict) and inner.get("refund") == "none":
        return
    from crowdraise.contracts.models import Contract
    from crowdraise.funding import refunds

    contract = Contract.objects.filter(pk=UUID(str(payload["contract_id"]))).first()
    if contract is None:
        return
    refunds.refund_contract_balance(
        contract,
        _termination_refund_reason(payload),
        idempotency_key=f"terminate:{contract.pk}:{payload.get('status_version')}",
    )


@events.subscribe("payment.late_received")
def refund_late_payment(event: OutboxEvent) -> None:
    """FUND-F09, module rule 8: money that arrived after the contract ended goes straight back."""
    from crowdraise.funding import refunds

    refunds.refund_late_payment(
        UUID(event.payload["payment_event_id"]), UUID(event.payload["contract_id"]), UUID(event.payload["phase_id"])
    )
