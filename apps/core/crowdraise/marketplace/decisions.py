"""Purchase disputes (MKT-F13): the CNTR subject `purchase`, and applying what an Admin decided.

ADMN changes the dispute's status; this module never does.
"""

from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.disputes.models import Dispute
from crowdraise.disputes.registry import SubjectContext
from crowdraise.distributions import constants as dc
from crowdraise.distributions import payout_holds
from crowdraise.marketplace import refunds
from crowdraise.marketplace.models import (
    DecisionStatus,
    MarketplaceRefund,
    Purchase,
    PurchaseDecision,
    PurchaseStatus,
    RefundCause,
    RefundStatus,
)
from crowdraise.milestones.outcomes import OutcomePending
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError

SUBJECT = "purchase"
OUTCOMES = ("refund", "continue")


def resolve(subject_id: UUID, user: User) -> SubjectContext | None:
    """The buyer's own paid purchase, locked; None (404) for everybody else, the seller included (MKT-A29)."""
    rows = Purchase.objects.select_for_update(of=("self",)).select_related("listing")
    purchase = rows.filter(pk=subject_id, buyer=user).first()
    if purchase is None or purchase.paid_at is None:
        return None
    if purchase.status == PurchaseStatus.REFUNDED or purchase.refunds.exists():
        raise DomainError("purchase_refunded", "This purchase was refunded.", 409)
    # CNTR only looks for duplicates of disputes that freeze a contract, so this subject checks its own.
    open_one = refunds.open_dispute(purchase)
    if open_one is not None:
        raise DomainError("dispute_already_open", "A dispute is already open.", 409, {"dispute_id": str(open_one.pk)})
    ends = purchase.paid_at + timedelta(days=platform_settings.get("dispute_window_days"))
    return SubjectContext(
        contract=None,
        purchase_id=purchase.pk,
        other_party_id=purchase.listing.seller_id,
        frozen_amount_minor=purchase.amount_minor - purchase.fee_minor,
        currency=purchase.currency,
        window_open=timezone.now() <= ends,
        window_ends_at=ends,
        freezes_contract=False,
    )


def freeze(dispute: Dispute) -> None:
    """Keep the seller's share out of the weekly payout."""
    payout_holds.create(
        scope=dc.SCOPE_SELLER,
        target_id=dispute.subject_id,
        source=dc.SOURCE_DISPUTE,
        reason="The buyer disputed this purchase.",
        actor=dispute.raised_by,
        dispute_id=dispute.pk,
    )


def decide(dispute: Dispute, *, outcome: str, actor: User, reason: str) -> PurchaseDecision:
    """Apply an Admin's decision. Safe to call twice. Raises `OutcomePending` while a refund waits for the provider.
    Don't call it inside a transaction (see `refunds.refund_purchase`)."""
    if dispute.subject_type != SUBJECT:
        raise DomainError("dispute_subject_mismatch", "The dispute is not about a purchase.", 422)
    if outcome not in OUTCOMES:
        raise DomainError("outcome_not_supported", "This outcome can't be applied to this dispute.", 422)
    if not dc.REASON_MIN <= len(reason.strip()) <= dc.REASON_MAX:
        message = f"{dc.REASON_MIN} to {dc.REASON_MAX} characters."
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"reason": [message]}})
    with transaction.atomic():
        purchase = Purchase.objects.select_for_update().get(pk=dispute.subject_id)
        decision, created = PurchaseDecision.objects.get_or_create(
            dispute=dispute,
            defaults={"purchase": purchase, "outcome": outcome, "decided_by": actor, "reason": reason},
        )
        if decision.outcome != outcome:
            raise DomainError(
                "already_decided", "This dispute was already decided.", 409, {"outcome": decision.outcome}
            )
        if decision.status == DecisionStatus.APPLIED:
            return decision
        if outcome == "continue" or purchase.status == PurchaseStatus.REFUNDED:
            _apply(decision)
            return decision
    refund = refunds.refund_purchase(
        purchase, cause=RefundCause.DISPUTE, actor=actor, reason=reason, enforce_policy=False
    )
    if refund.status != RefundStatus.SUCCEEDED:
        raise OutcomePending("refund", refund.last_error or "pending")
    decision.refresh_from_db()
    return decision


def _apply(decision: PurchaseDecision) -> None:
    for hold in payout_holds.active_for(dc.SCOPE_SELLER, decision.purchase_id):
        if hold.source == dc.SOURCE_DISPUTE:
            payout_holds.release(hold, actor=decision.decided_by, reason=decision.reason)
    decision.status = DecisionStatus.APPLIED
    decision.save(update_fields=["status", "updated_at"])


def _pending(refund: MarketplaceRefund) -> PurchaseDecision | None:
    return (
        PurchaseDecision.objects.select_related("decided_by")
        .filter(purchase_id=refund.purchase_id, outcome="refund", status=DecisionStatus.PENDING)
        .first()
    )


def refund_finished(refund: MarketplaceRefund) -> None:
    """Called in the transaction that completes a refund."""
    decision = _pending(refund)
    if decision is not None:
        _apply(decision)
        events.emit(
            "dispute.outcome_applied",
            {"dispute_id": str(decision.dispute_id)},
            dedupe_key=f"dispute.outcome_applied:{decision.dispute_id}",
        )


def refund_stuck(refund: MarketplaceRefund) -> None:
    """Called when a refund failed twice and waits for an Admin."""
    decision = _pending(refund)
    if decision is not None:
        events.emit(
            "dispute.outcome_failed",
            {"dispute_id": str(decision.dispute_id), "error": refund.last_error},
            dedupe_key=f"dispute.outcome_failed:{refund.pk}",
        )
