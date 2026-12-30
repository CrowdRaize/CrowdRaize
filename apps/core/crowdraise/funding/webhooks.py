"""Funding's payment webhook handler (FUND-F05): the verified `payment_request.succeeded` event is the only thing
that counts investor money. Registered as kind `funding` in `FundingConfig.ready()`."""

import logging
from typing import Any

from django.utils import timezone

from crowdraise import events
from crowdraise.contracts.models import Contract
from crowdraise.funding import applying
from crowdraise.funding import constants as c
from crowdraise.funding.models import FundingPhase, HeldPayment
from crowdraise.notifications import notify
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.types import ProviderEvent
from crowdraise.payments.webhooks import HandlerResult, uuid_or_none

logger = logging.getLogger(__name__)

FAILURE_TEXT = {
    "insufficient_funds": "Your bank account has insufficient funds.",
    "account_closed": "The bank account is closed.",
    "debit_not_authorized": "The bank account does not allow ACH debits.",
}
DEFAULT_FAILURE_TEXT = "Your bank could not process the payment."


def _locked(event: ProviderEvent) -> tuple[Contract | None, FundingPhase | None]:
    """Contract first, then phase (the CNTR lock order)."""
    md = event.data.get("metadata") or {}
    contract_id, phase_id = uuid_or_none(md.get("contract_id")), uuid_or_none(md.get("phase_id"))
    contract = Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first() if contract_id else None
    phase = FundingPhase.objects.select_for_update(no_key=True).filter(pk=phase_id).first() if phase_id else None
    return contract, phase


def _ids(contract: Contract | None, phase: FundingPhase | None) -> dict[str, Any]:
    return {"contract_id": contract.pk if contract else None, "phase_id": phase.pk if phase else None}


def _unapplied(record: PaymentEvent, result: str, reason: str, charge_id: str, **ids: Any) -> HandlerResult:
    """Parked: no ledger, phase or contract change (module rule 1). F07 lists these and alerts admins."""
    events.emit(
        "payment.event_unapplied",
        {"payment_event_id": str(record.pk), "reason": reason, "charge_id": charge_id},
        dedupe_key=f"payment.event_unapplied:{record.pk}",
    )
    logger.warning("funding.payment_unapplied", extra={"payment_event_id": str(record.pk), "reason": reason})
    return HandlerResult(result, False, reason, **ids)


def _succeeded(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    data, md = event.data, event.data.get("metadata") or {}
    contract, phase = _locked(event)
    ids = _ids(contract, phase)
    charge_id = str(data.get("charge_id") or "")
    held = HeldPayment.objects.select_for_update().filter(contract=contract).first() if contract else None
    if (
        contract is None
        or phase is None
        or phase.contract_id != contract.pk
        or held is None
        or not held.transfer_group
        or md.get("transfer_group") != held.transfer_group
    ):
        return _unapplied(record, "unmatched", "unknown_reference", charge_id, **ids)
    if charge_id and phase.provider_ref == charge_id:
        return HandlerResult("ignored", False, **ids)
    if data.get("amount_minor") != phase.amount_due_minor:
        return _unapplied(record, "mismatch", "amount_mismatch", charge_id, **ids)
    if str(data.get("currency") or "").upper() != phase.currency:
        return _unapplied(record, "mismatch", "currency_mismatch", charge_id, **ids)
    if str(data.get("payment_request_id") or "") != phase.payment_request_ref:
        return _unapplied(record, "unmatched", "superseded_request", charge_id, **ids)
    if phase.status == c.PAID:
        return _unapplied(record, "unmatched", "already_paid", charge_id, **ids)

    return applying.apply_succeeded(phase, record, charge_id)


def _current_request(event: ProviderEvent, phase: FundingPhase | None) -> bool:
    return phase is not None and str(event.data.get("payment_request_id") or "") == phase.payment_request_ref


def _processing(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    contract, phase = _locked(event)
    ids = _ids(contract, phase)
    if phase is not None and phase.status in (c.INSTRUCTIONS_SENT, c.OVERDUE) and _current_request(event, phase):
        if phase.payment_started_at is None:
            phase.payment_started_at = timezone.now()
            phase.save(update_fields=["payment_started_at", "updated_at"])
        return HandlerResult("processing_noted", False, **ids)
    return HandlerResult("ignored", False, **ids)


def _failed(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    contract, phase = _locked(event)
    ids = _ids(contract, phase)
    if (
        contract is None
        or phase is None
        or phase.contract_id != contract.pk
        or phase.status not in (c.INSTRUCTIONS_SENT, c.OVERDUE)
        or not _current_request(event, phase)
    ):
        return HandlerResult("ignored", False, **ids)
    reason = FAILURE_TEXT.get(str(event.data.get("failure_code") or ""), DEFAULT_FAILURE_TEXT)
    phase.status, phase.failure_kind, phase.failure_reason = c.FAILED, "failed", reason
    phase.save(update_fields=["status", "failure_kind", "failure_reason", "updated_at"])
    payload = {"contract_id": str(contract.pk), "phase_id": str(phase.pk), "seq": phase.seq}
    path = f"/contracts/{contract.pk}#payments"
    notify(
        contract.investor_id,
        "payment.failed",
        body=f"Your payment for phase {phase.seq} failed. {reason} Please pay again from the contract page.",
        payload=payload,
        path=path,
        dedupe_key=f"payment.failed:{event.id}",
    )
    notify(
        contract.founder_id,
        "payment.failed",
        body=f"The investor's payment for phase {phase.seq} failed. They have been asked to pay again.",
        payload=payload,
        path=path,
        dedupe_key=f"payment.failed:{event.id}",
    )
    events.emit(
        "payment.failed",
        {"contract_id": str(contract.pk), "phase_id": str(phase.pk)},
        dedupe_key=f"payment.failed:{event.id}",
    )
    return HandlerResult("failed_applied", True, **ids)


def _returned(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    """ACH return after success: recorded here; `funding.returns` reverses the money (FUND-F07)."""
    md = event.data.get("metadata") or {}
    contract_id, phase_id = uuid_or_none(md.get("contract_id")), uuid_or_none(md.get("phase_id"))
    events.emit(
        "payment.return_received",
        {
            "payment_event_id": str(record.pk),
            "contract_id": str(contract_id) if contract_id else None,
            "phase_id": str(phase_id) if phase_id else None,
            "charge_id": str(event.data.get("charge_id") or ""),
            "return_code": str(event.data.get("return_code") or "")[:10],
        },
        dedupe_key=f"payment.return_received:{record.pk}",
    )
    return HandlerResult("return_received", False, contract_id=contract_id, phase_id=phase_id)


_HANDLERS = {
    "payment_request.succeeded": _succeeded,
    "payment_request.processing": _processing,
    "payment_request.failed": _failed,
    "payment_request.returned": _returned,
}


def handle_funding(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    handler = _HANDLERS.get(event.type)
    if handler is None:
        logger.warning("payments.webhook.ignored", extra={"provider_event_id": event.id, "type": event.type})
        return HandlerResult("ignored", False)
    return handler(event, record)
