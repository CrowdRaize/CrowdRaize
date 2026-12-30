"""Unmatched payments (FUND-F07, module rule 1): verified money that could not be matched to a payable phase is
parked here for Admin review. Parking never touches contract, phase or ledger state; only an Admin action does.

    unmatched.apply_to_phase(item, phase, actor=admin, reason="Investor paid the right amount to an old request.")
    unmatched.dismiss(item, actor=admin, reason="Duplicate notice from the processor, no money moved.")
A refund of an unmatched payment is FUND-F09 (`refunds.refund_unmatched`).
"""

import logging
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.audit import services as audit
from crowdraise.contracts.models import Contract
from crowdraise.funding import alerts, applying
from crowdraise.funding import constants as c
from crowdraise.funding.models import FundingPhase, HeldPayment, UnmatchedPayment
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.webhooks import uuid_or_none
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)


def park(payload: dict[str, Any]) -> UnmatchedPayment | None:
    """Handle `payment.event_unapplied`: one `UnmatchedPayment` per payment event, one admin alert. Idempotent."""
    record_id = uuid_or_none(payload.get("payment_event_id"))
    record = PaymentEvent.objects.filter(pk=record_id).first() if record_id else None
    if record is None:
        return None
    reason = str(payload.get("reason") or "")
    if reason not in c.UNMATCHED_REASONS:
        reason = "unknown_reference"
    with transaction.atomic():
        item, created = UnmatchedPayment.objects.get_or_create(
            payment_event=record,
            defaults={
                "reason": reason,
                "amount_minor": record.amount_minor,
                "currency": record.currency,
                "charge_id": str(payload.get("charge_id") or "")[:100],
                "contract_id": record.contract_id,
                "phase_id": record.phase_id,
            },
        )
        if not created:
            return item
        amount = (
            money.format(item.amount_minor, item.currency)
            if item.amount_minor and item.currency
            else "an unknown amount"
        )
        alerts.notify_admins(
            "payment.unmatched",
            body=f"A payment of {amount} could not be matched to a phase ({reason}). It is parked for review.",
            payload={"unmatched_payment_id": str(item.pk), "reason": reason},
            path="/admin/monitoring/unmatched-payments",
            dedupe_key=f"payment.unmatched:{item.pk}",
        )
        events.emit(
            "payment.unmatched",
            {"payment_event_id": str(record.pk), "reason": reason},
            dedupe_key=f"payment.unmatched:{record.pk}",
        )
    logger.warning("funding.payment_unmatched", extra={"unmatched_payment_id": str(item.pk), "reason": reason})
    return item


def _check_reason(reason: str) -> str:
    text = (reason or "").strip()
    if not c.REASON_MIN <= len(text) <= c.REASON_MAX:
        raise DomainError(
            "validation_error",
            "Some fields are invalid.",
            400,
            {"fields": {"reason": [f"{c.REASON_MIN} to {c.REASON_MAX} characters."]}},
        )
    return text


def _cannot_apply(message: str, **details: Any) -> DomainError:
    return DomainError("cannot_apply", message, 422, details)


def _resolve(item: UnmatchedPayment, status: str, actor: Any, text: str) -> None:
    item.status, item.resolved_by, item.resolved_at = status, getattr(actor, "pk", None), timezone.now()
    item.resolution_note = text[:500]
    item.save(update_fields=["status", "resolved_by", "resolved_at", "resolution_note", "updated_at"])


def apply_to_phase(item: UnmatchedPayment, phase: FundingPhase, *, actor: Any, reason: str) -> UnmatchedPayment:
    """Count a parked payment towards `phase` (same amount due and currency, phase payable). Uses the same apply
    routine as the webhook. Idempotent: applying it again to the same phase returns the item unchanged."""
    text = _check_reason(reason)
    with transaction.atomic():
        locked = UnmatchedPayment.objects.select_for_update(no_key=True).select_related("payment_event").get(pk=item.pk)
        if locked.status == c.UNMATCHED_APPLIED and locked.phase_id == phase.pk:
            return locked
        if locked.status != c.UNMATCHED_OPEN:
            raise DomainError(
                "unmatched_not_open", "This payment was already resolved.", 409, {"status": locked.status}
            )
        contract = Contract.objects.select_for_update(no_key=True).get(pk=phase.contract_id)
        target = FundingPhase.objects.select_for_update(no_key=True).get(pk=phase.pk)
        held = HeldPayment.objects.filter(contract=contract, status=c.OPEN).exclude(transfer_group="").first()
        if locked.amount_minor != target.amount_due_minor or (locked.currency or "").upper() != target.currency:
            raise _cannot_apply(
                "The payment amount does not match what is due for this phase.",
                amount_minor=locked.amount_minor,
                amount_due_minor=target.amount_due_minor,
            )
        if target.status not in c.ISSUABLE or contract.status not in c.FUNDING_STATES or held is None:
            raise _cannot_apply("This phase cannot take a payment now.", phase_status=target.status)
        if locked.charge_id and FundingPhase.objects.filter(provider_ref=locked.charge_id).exists():
            raise _cannot_apply("This payment was already counted for a phase.")
        before = {"status": locked.status, "contract_id": _s(locked.contract_id), "phase_id": _s(locked.phase_id)}
        outcome = applying.apply_succeeded(target, locked.payment_event, locked.charge_id)
        record = locked.payment_event
        record.result, record.applied, record.journal_entry = "applied_by_admin", True, outcome.entry
        record.contract_id, record.phase_id = contract.pk, target.pk
        record.save(update_fields=["result", "applied", "journal_entry", "contract_id", "phase_id", "updated_at"])
        locked.contract_id, locked.phase_id = contract.pk, target.pk
        locked.save(update_fields=["contract_id", "phase_id", "updated_at"])
        _resolve(locked, c.UNMATCHED_APPLIED, actor, text)
        audit.record(
            actor=actor,
            action="funding.unmatched_applied",
            target_type="unmatched_payment",
            target_id=locked.pk,
            data={
                "before": before,
                "after": {"status": locked.status, "contract_id": str(contract.pk), "phase_id": str(target.pk)},
                "journal_entry_id": str(outcome.entry.pk) if outcome.entry else None,
                "result": outcome.result,
                "reason": text,
            },
        )
    return locked


def dismiss(item: UnmatchedPayment, *, actor: Any, reason: str) -> UnmatchedPayment:
    """Close a parked event that carried no money (amount 0 or unknown). Idempotent."""
    text = _check_reason(reason)
    with transaction.atomic():
        locked = UnmatchedPayment.objects.select_for_update(no_key=True).get(pk=item.pk)
        if locked.status == c.UNMATCHED_DISMISSED:
            return locked
        if locked.status != c.UNMATCHED_OPEN:
            raise DomainError(
                "unmatched_not_open", "This payment was already resolved.", 409, {"status": locked.status}
            )
        if locked.amount_minor:
            raise DomainError(
                "cannot_dismiss", "A payment that carried money must be applied or refunded, not dismissed.", 422
            )
        before = {"status": locked.status}
        _resolve(locked, c.UNMATCHED_DISMISSED, actor, text)
        audit.record(
            actor=actor,
            action="funding.unmatched_dismissed",
            target_type="unmatched_payment",
            target_id=locked.pk,
            data={"before": before, "after": {"status": locked.status}, "reason": text},
        )
    return locked


def _s(value: UUID | None) -> str | None:
    return str(value) if value else None
