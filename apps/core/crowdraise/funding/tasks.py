import logging
from typing import Any
from uuid import UUID

from celery import Task, shared_task

from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = logging.getLogger(__name__)

MAX_RETRIES = 5


@shared_task(
    bind=True,
    name="funding.create_held_payment",
    ignore_result=True,
    acks_late=True,
    autoretry_for=(ProviderError, ProviderUnavailable),
    retry_backoff=30,
    max_retries=MAX_RETRIES,
)
def create_held_payment_task(self: Task[Any, Any], contract_id: str) -> bool:
    """Open the contract's held payment at the processor (FUND-F03). Retries processor failures with backoff;
    after the last retry logs ERROR `held_payment.create_failed` (rerun with `manage.py backfill_held_payments`)."""
    from crowdraise.funding import services

    try:
        return services.ensure_held_payment(UUID(contract_id))
    except (ProviderError, ProviderUnavailable):
        if self.request.retries >= MAX_RETRIES:
            logger.error(
                "held_payment.create_failed", extra={"contract_id": contract_id, "attempts": self.request.retries + 1}
            )
        raise


@shared_task(name="funding.create_phases", ignore_result=True, acks_late=True)
def create_phases_task(contract_id: str) -> int:
    """Turn the signed funding terms into phases (FUND-F04); idempotent."""
    from crowdraise.funding import phases

    return phases.create_phases(UUID(contract_id))


@shared_task(name="funding.open_due_phases", ignore_result=True)
def open_due_phases_task() -> int:
    """Every 10 minutes (beat) and after held payment, phase, accreditation and switch events."""
    from crowdraise.funding import services

    return services.open_due_phases()


@shared_task(name="funding.move_to_financial_account", ignore_result=True, acks_late=True)
def move_to_financial_account_task(phase_id: str) -> bool:
    """After `phase.paid`: move the phase amount into the contract's financial account (FUND-F07)."""
    from crowdraise.funding import treasury

    move = treasury.ensure_in_move(UUID(phase_id))
    return move is not None and treasury.execute(move.pk)


@shared_task(name="funding.execute_treasury_move", ignore_result=True, acks_late=True)
def execute_treasury_move_task(move_id: str) -> bool:
    """One automatic attempt of a treasury move (the retry after the delay, reversals, the safety net)."""
    from crowdraise.funding import treasury

    return treasury.execute(UUID(move_id))


@shared_task(name="funding.retry_treasury_moves", ignore_result=True)
def retry_treasury_moves_task() -> int:
    """Every 30 minutes (beat): re-enqueue stuck treasury moves (`manage.py retry_treasury_moves` does the same)."""
    from crowdraise.funding import treasury

    return treasury.retry_stuck()


@shared_task(name="funding.process_phase_deadlines", ignore_result=True)
def process_phase_deadlines_task() -> dict[str, int]:
    """Every 15 minutes (beat): reminders, overdue marking and funding default (FUND-F08)."""
    from crowdraise.funding import deadlines

    return deadlines.process().as_log()


@shared_task(name="funding.execute_refund", ignore_result=True, acks_late=True)
def execute_refund_task(refund_id: str) -> bool:
    """One automatic attempt of a refund (FUND-F09): money back from the financial account, processor refund, ledger."""
    from crowdraise.funding import refunds

    return refunds.execute(UUID(refund_id))
