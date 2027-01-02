"""Refunds of purchases (MKT-F10). One function for a buyer's request, a dispute and an Admin.

Access ends first, in its own transaction; then the provider returns the full price; then the sale is reversed. Lock
order: purchase, refund.
"""

from datetime import timedelta
from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise import events, ledger
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.disputes.models import CLOSED, Dispute
from crowdraise.funding import alerts, retries
from crowdraise.marketplace import access, buying, runs
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import (
    AgentRun,
    MarketplaceRefund,
    Purchase,
    PurchaseStatus,
    RefundCause,
    RefundStatus,
    RunStatus,
)
from crowdraise.notifications.services import notify
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.services import provider
from crowdraise.payments.types import ProviderEvent
from crowdraise.payments.webhooks import HandlerResult
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

STALE_MINUTES = 10  # a pending refund without a retry on its way belongs to a worker that died
_TEXT = {
    "window": "The 14 days for a refund are over.",
    "downloaded": "You downloaded this agent, so it can't be refunded.",
    "used": "You used this agent, so it can't be refunded.",
    "active_run": "A run of this agent is still going. Try again when it has finished.",
}


def open_dispute(purchase: Purchase) -> Dispute | None:
    rows = Dispute.objects.filter(subject_type="purchase", subject_id=purchase.pk)
    return rows.exclude(status__in=CLOSED).first()


def _check_policy(purchase: Purchase) -> None:
    dispute = open_dispute(purchase)
    if dispute is not None:
        raise DomainError(
            "dispute_open", "CrowdRaise is reviewing your dispute first.", 409, {"dispute_id": str(dispute.pk)}
        )
    reason = None
    if purchase.refundable_until is None or timezone.now() > purchase.refundable_until:
        reason = "window"
    elif purchase.first_downloaded_at is not None:
        reason = "downloaded"
    elif AgentRun.objects.filter(purchase=purchase, status=RunStatus.SUCCEEDED).exists():
        reason = "used"
    elif AgentRun.objects.filter(purchase=purchase, status__in=runs.ACTIVE).exists():
        reason = "active_run"
    if reason:
        raise DomainError("refund_not_allowed", _TEXT[reason], 409, {"reason": reason})


def request_refund(user: User, purchase_id: Any, reason: str) -> MarketplaceRefund:
    """The buyer's own request. Asking again shows the refund that is there."""
    purchase = access.find(user, purchase_id)
    if purchase is None or purchase.status in (PurchaseStatus.PENDING, PurchaseStatus.EXPIRED):
        raise access.not_found()
    return refund_purchase(purchase, cause=RefundCause.BUYER_REQUEST, actor=user, reason=reason)


def refund_purchase(
    purchase: Purchase, *, cause: str, actor: User | None, reason: str, enforce_policy: bool = True
) -> MarketplaceRefund:
    """End the access and give the money back. Don't call it inside a transaction: the provider is asked after the
    first step is saved. `status` of the result says whether the money is back yet."""
    with transaction.atomic():
        row = Purchase.objects.select_for_update(of=("self",)).select_related("listing").get(pk=purchase.pk)
        existing = MarketplaceRefund.objects.filter(purchase=row).first()
        if existing is not None:
            return existing
        if row.status not in access.USABLE:
            raise DomainError("purchase_refunded", "This purchase was already refunded.", 409)
        if enforce_policy:
            _check_policy(row)
        refund = MarketplaceRefund.objects.create(
            purchase=row,
            amount_minor=row.amount_minor,
            currency=row.currency,
            cause=cause,
            reason=reason,
            requested_by=actor,
        )
        row.access_revoked_at = timezone.now()
        row.save(update_fields=["access_revoked_at", "updated_at"])
        audit.record(
            actor=actor,
            action="marketplace.refund_started",
            target_type="agent_purchase",
            target_id=row.pk,
            data={"refund_id": str(refund.pk), "cause": str(cause), "amount_minor": refund.amount_minor},
        )
    execute(refund.pk)
    refund.refresh_from_db()
    return refund


# --- The money ----------------------------------------------------------------------------------------------------


def _enqueue(refund_id: Any, *, countdown: int = 0) -> None:
    from crowdraise.marketplace.tasks import refund_task

    transaction.on_commit(lambda: refund_task.apply_async(args=(str(refund_id),), countdown=countdown))


def _call(refund: MarketplaceRefund) -> tuple[str, str, bool]:
    """Returns `(ref, error, definite)`; see `seller_payouts._call`."""
    suffix = f"#r{refund.key_version}" if refund.key_version else ""
    try:
        result = provider().refund(
            payment_request_id=refund.purchase.payment_request_ref,
            amount_minor=refund.amount_minor,
            currency=refund.currency,
            source_financial_account_id=None,
            transfer_group=f"purchase_{refund.purchase_id}",
            reason="marketplace_refund",
            idempotency_key=f"mkt-refund:{refund.pk}{suffix}",
        )
    except (ProviderError, ProviderUnavailable):
        return "", "provider_error", False
    except DomainError as exc:
        return "", exc.code[:50], True
    if result.status != "succeeded":
        return result.id, (result.failure_code or "failed")[:50], True
    return result.id, "", True


def execute(refund_id: Any, *, automatic: bool = True) -> bool:
    """One attempt; True when the money is back, now or before. `automatic=False` is an Admin-confirmed try."""
    refund = MarketplaceRefund.objects.select_related("purchase").filter(pk=refund_id).first()
    if refund is None:
        return False
    if refund.status == RefundStatus.SUCCEEDED:
        return True
    if automatic and refund.status == RefundStatus.FAILED:
        return False
    if refund.amount_minor == 0 or refund.purchase.status == PurchaseStatus.REFUNDED:
        # Nothing was paid, or the buyer's bank took the payment back in the meantime.
        complete(refund.pk, "")
        return True
    ref, error, definite = _call(refund)
    if error:
        _failed(refund.pk, error, definite=definite, automatic=automatic, provider_ref=ref)
        return False
    complete(refund.pk, ref)
    return True


def _locked(refund_id: Any) -> MarketplaceRefund:
    purchase_id = MarketplaceRefund.objects.values_list("purchase_id", flat=True).get(pk=refund_id)
    Purchase.objects.select_for_update().get(pk=purchase_id)
    rows = MarketplaceRefund.objects.select_for_update(of=("self",))
    return rows.select_related("purchase__listing", "purchase__listing_version").get(pk=refund_id)


@transaction.atomic
def complete(refund_id: Any, provider_ref: str) -> None:
    refund = _locked(refund_id)
    if refund.status == RefundStatus.SUCCEEDED:
        return
    purchase = refund.purchase
    if refund.amount_minor and purchase.status != PurchaseStatus.REFUNDED:
        sale_key, _ = buying.entry_keys(purchase.pk)
        for entry in ledger.entries_for_keys([sale_key]):  # the processing cost stays with the platform
            ledger.reverse(entry, idempotency_key=f"mkt-refund:{refund.pk}", reason="Marketplace refund")
    refund.status, refund.provider_ref, refund.last_error = RefundStatus.SUCCEEDED, provider_ref, ""
    refund.completed_at = timezone.now()
    refund.save()
    purchase.status = PurchaseStatus.REFUNDED
    purchase.save(update_fields=["status", "updated_at"])
    retries.cancel_open("refund", refund.pk)
    audit.record(
        actor=None,
        action="marketplace.purchase_refunded",
        target_type="agent_purchase",
        target_id=purchase.pk,
        data={"refund_id": str(refund.pk), "cause": refund.cause, "amount_minor": refund.amount_minor},
    )
    _announce(refund)
    from crowdraise.marketplace import decisions

    decisions.refund_finished(refund)


def _announce(refund: MarketplaceRefund) -> None:
    purchase = refund.purchase
    payload = {
        "purchase_id": str(purchase.pk),
        "listing_id": str(purchase.listing_id),
        "seller_id": str(purchase.listing.seller_id),
        "cause": refund.cause,
    }
    events.emit("purchase.refunded", payload, dedupe_key=f"purchase.refunded:{purchase.pk}")
    title = buying.title_of(purchase)
    back = "The money is on its way back to you. " if refund.amount_minor else ""
    for user_id, body, path in (
        (
            purchase.buyer_id,
            f"Your purchase of {title} was refunded. {back}You no longer have access.",
            f"/marketplace/purchases/{purchase.pk}",
        ),
        (purchase.listing.seller_id, f"A purchase of {title} was refunded.", "/seller/earnings"),
    ):
        notify(
            user_id,
            "purchase.refunded",
            body=body,
            payload=payload,
            path=path,
            dedupe_key=f"purchase.refunded:{purchase.pk}:{user_id}",
        )


@transaction.atomic
def _failed(refund_id: Any, error: str, *, definite: bool, automatic: bool, provider_ref: str) -> None:
    refund = _locked(refund_id)
    if refund.status == RefundStatus.SUCCEEDED:
        return
    refund.attempts += 1
    refund.last_error = error
    refund.provider_ref = provider_ref or refund.provider_ref
    refund.key_version += int(definite)
    again = automatic and refund.attempts < c.AUTO_ATTEMPTS
    refund.status = RefundStatus.PENDING if again else RefundStatus.FAILED
    refund.save()
    if again:
        _enqueue(refund.pk, countdown=settings.MONEY_RETRY_DELAY_SECONDS)
    elif automatic:
        retries.request_retry("refund", c.REF_REFUND, refund.pk, contract_id=None, error=error)
        from crowdraise.marketplace import decisions

        decisions.refund_stuck(refund)
    logger.warning("marketplace.refund_failed", refund_id=str(refund.pk), error=error, attempts=refund.attempts)


def sweep_pending() -> int:
    """Daily (beat): try refunds again whose worker died between the steps."""
    limit = timezone.now() - timedelta(minutes=STALE_MINUTES, seconds=settings.MONEY_RETRY_DELAY_SECONDS)
    stuck = MarketplaceRefund.objects.filter(status=RefundStatus.PENDING, updated_at__lt=limit)
    found = list(stuck.values_list("pk", flat=True))
    for pk in found:
        _enqueue(pk)
    return len(found)


# --- Admin retries and late webhooks ----------------------------------------------------------------------------------


def retry(request: Any) -> bool:
    return execute(request.ref_id, automatic=False)


def last_error(refund_id: Any) -> str:
    return MarketplaceRefund.objects.filter(pk=refund_id).values_list("last_error", flat=True).first() or ""


def retry_amount(refund_id: Any) -> tuple[int, str] | None:
    return MarketplaceRefund.objects.filter(pk=refund_id).values_list("amount_minor", "currency").first()


def handle_refund_event(event: ProviderEvent, record: PaymentEvent) -> HandlerResult | None:
    """`refund.*` webhooks FUND doesn't know: ours, or None."""
    ref = str(event.data.get("id") or event.data.get("refund_id") or "")
    refund = MarketplaceRefund.objects.filter(provider_ref=ref).first() if ref else None
    if refund is None:
        return None
    status = str(event.data.get("status") or event.type.split(".", 1)[-1])
    if refund.status == RefundStatus.SUCCEEDED:
        if status == "failed":
            alerts.notify_admins(
                "transfer.failed",
                body="A refund of an agent that had succeeded is now reported as failed. Please check it.",
                payload={"refund_id": str(refund.pk), "purchase_id": str(refund.purchase_id)},
                area=c.ADMIN_AREA,
                dedupe_key=f"marketplace.refund_contradiction:{refund.pk}",
            )
        return HandlerResult("ignored", False)
    if status == "succeeded":
        complete(refund.pk, ref)
        return HandlerResult("refund_succeeded", True)
    return HandlerResult("ignored", False)  # a failure of this try was counted when the provider answered
