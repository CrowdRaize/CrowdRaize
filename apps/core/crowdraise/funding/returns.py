"""ACH returns after success (FUND-F07, module rule 15): the investor's bank pulled back a payment that had looked
successful. The postings are reversed exactly, the phase fails, the treasury move is reversed and everyone is told.

Contract state never moves backwards (CNTR has no such edge): when the contract already left funding, or the held
balance goes below 0, the contract is put on hold and an Admin decides.
"""

import logging
from typing import Any

from django.db import transaction

from crowdraise import contracts, events, ledger
from crowdraise.audit import services as audit
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import alerts, treasury
from crowdraise.funding import constants as c
from crowdraise.funding import held as held_mod
from crowdraise.funding.models import FundingPhase
from crowdraise.ledger.models import JournalEntry
from crowdraise.notifications import notify
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.webhooks import uuid_or_none
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)

APPLIED = "return_applied"
IGNORED = "return_ignored"


def _mark(record: PaymentEvent, result: str, entry: JournalEntry | None = None) -> None:
    record.result, record.applied, record.journal_entry = result, entry is not None, entry
    record.save(update_fields=["result", "applied", "journal_entry", "updated_at"])


def handle_return(payload: dict[str, Any]) -> str:
    """Apply one `payment.return_received` event. Idempotent: a replay finds the event already handled."""
    record_id = uuid_or_none(payload.get("payment_event_id"))
    with transaction.atomic():
        record = PaymentEvent.objects.select_for_update(no_key=True).filter(pk=record_id).first() if record_id else None
        if record is None:
            return IGNORED
        if record.result in (APPLIED, IGNORED):
            return record.result
        contract_id, phase_id = uuid_or_none(payload.get("contract_id")), uuid_or_none(payload.get("phase_id"))
        contract = (
            Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first() if contract_id else None
        )
        phase = FundingPhase.objects.select_for_update(no_key=True).filter(pk=phase_id).first() if phase_id else None
        charge_id = str(payload.get("charge_id") or "")
        entry = treasury.payment_in_entry(phase) if phase is not None else None
        if (
            contract is None
            or phase is None
            or phase.contract_id != contract.pk
            or phase.status != c.PAID
            or not charge_id
            or phase.provider_ref != charge_id
            or entry is None
        ):
            _mark(record, IGNORED)
            logger.info("funding.return_ignored", extra={"payment_event_id": str(record.pk)})
            return IGNORED
        code = str(payload.get("return_code") or "")
        reversal = _reverse(entry, record)
        _fail_phase(phase, code)
        treasury.reverse_for_return(phase, entry, reversal)
        held_after = held_mod.balance(contract)
        on_hold = contract.status not in c.FUNDING_STATES or held_after < 0
        if on_hold:
            _hold(contract, phase)
        _tell(contract, phase, record, on_hold)
        audit.record(
            actor=None,
            action="funding.payment_returned",
            target_type="funding_phase",
            target_id=phase.pk,
            data={
                "return_code": code,
                "payment_in_id": str(entry.pk),
                "return_reversal_id": str(reversal.pk),
                "contract_status": contract.status,
                "held_after_minor": held_after,
                "on_hold": on_hold,
            },
        )
        events.emit(
            "payment.returned",
            {"contract_id": str(contract.pk), "phase_id": str(phase.pk)},
            dedupe_key=f"payment.returned:{record.pk}",
        )
        _mark(record, APPLIED, reversal)
    logger.warning("funding.return", extra={"phase_id": str(phase.pk), "code": code})
    return APPLIED


def _reverse(entry: JournalEntry, record: PaymentEvent) -> JournalEntry:
    """`return_reversal`: the exact negation of the phase's `payment_in` entry."""
    lines = [(p.account, -p.amount_minor) for p in entry.postings.select_related("account")]
    reversal: JournalEntry = ledger.post(
        "return_reversal",
        (entry.ref_type, entry.ref_id),
        lines,
        f"return:{record.provider_event_id}",
        contract_id=entry.contract_id,
        memo="ACH return",
        reverses=entry,
    )
    return reversal


def _fail_phase(phase: FundingPhase, code: str) -> None:
    phase.status, phase.failure_kind = c.FAILED, "returned"
    phase.failure_reason = c.RETURN_TEXT.get(code, c.DEFAULT_RETURN_TEXT)
    phase.paid_at = None
    phase.save(update_fields=["status", "failure_kind", "failure_reason", "paid_at", "updated_at"])


def _hold(contract: Contract, phase: FundingPhase) -> None:
    try:
        contracts.set_hold(contract, source=c.HOLD_SOURCE, reason=c.RETURN_HOLD_REASON, actor=Actor.system("funding"))
    except DomainError as exc:  # a terminal contract cannot be held; the admin alert still goes out
        logger.warning("funding.return_hold_refused", extra={"contract_id": str(contract.pk), "code": exc.code})
    alerts.notify_admins(
        "contract.held",
        body=(
            f"The investor's bank returned the payment for phase {phase.seq} after the contract had moved on. "
            "The contract is on hold until an Admin decides what to do."
        ),
        payload={"contract_id": str(contract.pk), "phase_id": str(phase.pk), "reason": c.RETURN_HOLD_REASON},
        path=f"/admin/contracts/{contract.pk}",
        dedupe_key=f"funding.return_hold:{phase.pk}:{contract.status}",
    )


def _tell(contract: Contract, phase: FundingPhase, record: PaymentEvent, on_hold: bool) -> None:
    payload = {"contract_id": str(contract.pk), "phase_id": str(phase.pk), "seq": phase.seq}
    path = f"/contracts/{contract.pk}#payments"
    key = f"payment.returned:{record.pk}"
    investor_next = (
        "The contract is on hold while our team reviews it." if on_hold else "Please pay again from the contract page."
    )
    notify(
        contract.investor_id,
        "payment.returned",
        body=f"{phase.failure_reason} Phase {phase.seq} is no longer paid. {investor_next}",
        payload=payload,
        path=path,
        dedupe_key=key,
    )
    notify(
        contract.founder_id,
        "payment.returned",
        body=f"The investor's bank returned the payment for phase {phase.seq}. The money is no longer held.",
        payload=payload,
        path=path,
        dedupe_key=key,
    )
    alerts.notify_admins(
        "payment.returned",
        body=f"An ACH payment for phase {phase.seq} was returned by the investor's bank.",
        payload=payload,
        path=f"/admin/contracts/{contract.pk}",
        dedupe_key=key,
    )
