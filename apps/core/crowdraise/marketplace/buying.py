"""Buying an agent (MKT-F04). The verified payment, and nothing else, gives access and splits the money."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise import events, ledger
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.audit.pii import assert_no_pii
from crowdraise.ledger.models import JournalEntry
from crowdraise.marketplace import browse
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.access import USABLE
from crowdraise.marketplace.models import AgentListing, Purchase, PurchaseStatus
from crowdraise.notifications.services import notify
from crowdraise.onboarding.eligibility import assert_financial_eligible
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.services import provider
from crowdraise.payments.types import ProviderEvent
from crowdraise.payments.webhooks import HandlerResult, uuid_or_none
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable
from crowdraise.startups.models import Startup

logger = structlog.get_logger(__name__)

CARD = "card"
METHODS = (CARD, "ach_debit")
CLOSED = (PurchaseStatus.REFUNDED, PurchaseStatus.EXPIRED)


def platform_fee(amount_minor: int) -> int:
    """10%, rounded half up (A-09)."""
    return money.percent_of(amount_minor, c.PLATFORM_FEE_PCT)


def title_of(purchase: Purchase) -> str:
    """The title for a message. Notifications refuse email-like text, and a title must not block a payment."""
    title = str(purchase.listing_version.content["title"])
    try:
        assert_no_pii(title)
    except ValueError:
        return "An agent"
    return f'"{title}"'


# --- Checkout -----------------------------------------------------------------------------------------------------


def _startup(user: User, startup_id: Any) -> Startup | None:
    if startup_id is None:
        return None
    startup = Startup.objects.filter(pk=startup_id, owner=user).first()
    if startup is None:
        raise DomainError("not_found", "Not found.", 404)
    return startup


def _active_row(user: User, listing: AgentListing, startup: Startup | None) -> Purchase:
    """The one open purchase of this buyer, listing and startup, locked; created when there is none."""
    rows = Purchase.objects.select_for_update().filter(buyer=user, listing=listing, startup=startup)
    rows = rows.exclude(status__in=CLOSED)
    row = rows.first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            return Purchase.objects.create(
                buyer=user,
                listing=listing,
                listing_version=browse.live_version(listing),
                startup=startup,
                checkout_at=timezone.now(),
            )
    except IntegrityError:  # another checkout of the same buyer won
        return rows.get()


def buy(user: User, listing_id: Any, *, startup_id: Any = None, method: str = CARD) -> Purchase:
    """Start (or continue) a checkout. Free purchases are `paid` at once; the others wait for the webhook."""
    with transaction.atomic():
        listing = browse.get_on_sale(listing_id)
        if listing.seller_id == user.pk:
            raise DomainError("own_listing", "You can't buy your own listing.", 409)
        assert_financial_eligible(user)
        purchase = _active_row(user, listing, _startup(user, startup_id))
        if purchase.status in USABLE:
            raise DomainError(
                "already_purchased", "You already have this agent.", 409, {"purchase_id": str(purchase.pk)}
            )
        if purchase.payment_started_at is not None:  # a bank debit is on its way: never ask for the money twice
            return purchase
        version = browse.live_version(listing)
        charged = browse.charging_enabled() and version.price_minor > 0
        amount = version.price_minor if charged else 0
        unchanged = (purchase.listing_version_id, purchase.amount_minor, purchase.method) == (
            version.pk,
            amount,
            method,
        )
        open_ref = purchase.payment_request_ref if charged and unchanged else ""
        if not open_ref:
            _new_checkout(purchase, version, amount, method if charged else "")
        if not charged:
            _mark_paid(purchase, charged=False)
            return purchase
    return _checkout_link(purchase, open_ref)


def _new_checkout(purchase: Purchase, version: Any, amount_minor: int, method: str) -> None:
    """Fix the version and the amount. A payment on an older request no longer matches and is parked."""
    purchase.listing_version = version
    purchase.amount_minor, purchase.fee_minor = amount_minor, platform_fee(amount_minor)
    purchase.currency, purchase.method = version.currency, method
    purchase.payment_request_ref = purchase.checkout_url = ""
    purchase.processing_cost_minor = 0
    purchase.attempt += 1
    purchase.checkout_at = timezone.now()
    purchase.save()


def _checkout_link(purchase: Purchase, open_ref: str) -> Purchase:
    """Ask the processor for the link, outside any transaction. When that fails the purchase stays `pending`."""
    try:
        if open_ref:
            if provider().get_payment_request(open_ref).status in ("requires_payment_method", "processing"):
                return purchase
            with transaction.atomic():
                purchase = Purchase.objects.select_for_update().select_related("listing_version").get(pk=purchase.pk)
                if purchase.status != PurchaseStatus.PENDING or purchase.payment_request_ref != open_ref:
                    return purchase  # paid, or renewed by another request, in the meantime
                _new_checkout(purchase, purchase.listing_version, purchase.amount_minor, purchase.method)
        attempt = purchase.attempt
        cost = provider().estimate_processing_cost(
            amount_minor=purchase.amount_minor, currency=purchase.currency, method=purchase.method
        )
        url = f"{settings.FRONTEND_BASE_URL}/marketplace/purchases/{purchase.pk}"
        request = provider().create_payment_request(
            amount_minor=purchase.amount_minor,
            currency=purchase.currency,
            method=purchase.method,
            metadata={"kind": c.PAYMENT_KIND, "purchase_id": str(purchase.pk), "attempt": str(attempt)},
            success_url=f"{url}?result=success",
            cancel_url=f"{url}?result=cancel",
            idempotency_key=f"mkt-buy:{purchase.pk}:{attempt}",
        )
    except (ProviderError, ProviderUnavailable) as exc:
        logger.warning("marketplace.checkout_failed", purchase_id=str(purchase.pk))
        raise DomainError("provider_unavailable", "Payments are unavailable right now. Try again.", 503) from exc
    with transaction.atomic():
        row = Purchase.objects.select_for_update().get(pk=purchase.pk)
        if row.status == PurchaseStatus.PENDING and row.attempt == attempt:
            row.payment_request_ref, row.checkout_url = request.id, request.url
            row.processing_cost_minor = cost
            row.save()
    return row


def _mark_paid(purchase: Purchase, *, charged: bool) -> None:
    now = timezone.now()
    purchase.status, purchase.charged, purchase.paid_at = PurchaseStatus.PAID, charged, now
    purchase.refundable_until = now + timedelta(days=c.REFUND_WINDOW_DAYS)
    purchase.payment_started_at, purchase.checkout_url = None, ""
    purchase.save()
    payload = {
        "purchase_id": str(purchase.pk),
        "listing_id": str(purchase.listing_id),
        "seller_id": str(purchase.listing.seller_id),
    }
    events.emit("purchase.completed", payload, dedupe_key=f"purchase.completed:{purchase.pk}")
    title = title_of(purchase)
    for user_id, body, path in (
        (purchase.buyer_id, f"{title} is ready to use.", f"/marketplace/purchases/{purchase.pk}"),
        (purchase.listing.seller_id, f"{title} has a new buyer.", "/seller/earnings"),
    ):
        notify(
            user_id,
            "purchase.completed",
            body=body,
            payload=payload,
            path=path,
            dedupe_key=f"purchase.completed:{purchase.pk}:{user_id}",
        )
    audit.record(
        actor=None if charged else purchase.buyer,
        action="marketplace.purchase_completed",
        target_type="agent_purchase",
        target_id=purchase.pk,
        data={"amount_minor": purchase.amount_minor, "charged": charged, "attempt": purchase.attempt},
    )
    logger.info("marketplace.purchase_completed", purchase_id=str(purchase.pk), charged=charged)


# --- Ledger -------------------------------------------------------------------------------------------------------


def entry_keys(purchase_id: UUID) -> tuple[str, str]:
    """The sale and the processing cost. A refund (MKT-F10) reverses only the first."""
    return f"mkt-buy:{purchase_id}", f"mkt-buy-cost:{purchase_id}"


def platform_account(kind: str, currency: str) -> Any:
    return ledger.account(kind, ("platform", None), currency)


def post_processing_cost(ref: tuple[str, UUID], cost_minor: int, currency: str, key: str) -> None:
    """The platform absorbs the processor's cost from its fee (MKT-A8)."""
    if cost_minor:
        ledger.post(
            "adjustment",
            ref,
            [
                (platform_account("platform_fees", currency), -cost_minor),
                (platform_account("processing_costs", currency), cost_minor),
            ],
            key,
            memo="Marketplace processing cost",
        )


def _post_sale(purchase: Purchase) -> JournalEntry:
    sale_key, cost_key = entry_keys(purchase.pk)
    amount, fee, currency = purchase.amount_minor, purchase.fee_minor, purchase.currency
    lines = [
        (platform_account("provider_clearing", currency), -amount),
        (ledger.account("marketplace_payable", ("user", purchase.listing.seller_id), currency), amount - fee),
    ]
    if fee:
        lines.append((platform_account("platform_fees", currency), fee))
    ref = ("purchase", purchase.pk)
    entry: JournalEntry = ledger.post("payment_in", ref, lines, sale_key, memo="Marketplace purchase")
    post_processing_cost(ref, purchase.processing_cost_minor, currency, cost_key)
    return entry


# --- Webhook ------------------------------------------------------------------------------------------------------


def park(record: PaymentEvent, result: str, reason: str, charge_id: str) -> HandlerResult:
    """Money that fits nothing waits for an Admin (FUND-F07)."""
    events.emit(
        "payment.event_unapplied",
        {"payment_event_id": str(record.pk), "reason": reason, "charge_id": charge_id},
        dedupe_key=f"payment.event_unapplied:{record.pk}",
    )
    logger.warning("marketplace.payment_unapplied", payment_event_id=str(record.pk), reason=reason)
    return HandlerResult(result, False, reason)


def _locked(event: ProviderEvent) -> Purchase | None:
    pk = uuid_or_none((event.data.get("metadata") or {}).get("purchase_id"))
    if pk is None:
        return None
    rows = Purchase.objects.select_for_update(of=("self",)).select_related("listing", "listing_version", "buyer")
    return rows.filter(pk=pk).first()


def _is_current(event: ProviderEvent, purchase: Purchase) -> bool:
    return str(event.data.get("payment_request_id") or "") == purchase.payment_request_ref != ""


def _succeeded(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    purchase, charge_id = _locked(event), str(event.data.get("charge_id") or "")
    if purchase is None:
        return park(record, "unmatched", "unknown_reference", charge_id)
    if charge_id and purchase.charge_id == charge_id:
        return HandlerResult("ignored", False)
    if not _is_current(event, purchase):
        return park(record, "unmatched", "superseded_request", charge_id)
    if purchase.status != PurchaseStatus.PENDING:
        return park(record, "unmatched", "already_paid", charge_id)
    if event.data.get("amount_minor") != purchase.amount_minor:
        return park(record, "mismatch", "amount_mismatch", charge_id)
    if str(event.data.get("currency") or "").upper() != purchase.currency:
        return park(record, "mismatch", "currency_mismatch", charge_id)
    entry = _post_sale(purchase)
    purchase.charge_id = charge_id
    _mark_paid(purchase, charged=True)
    return HandlerResult("purchase_paid", True, entry=entry)


def _processing(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    purchase = _locked(event)
    if purchase is None or purchase.status != PurchaseStatus.PENDING or not _is_current(event, purchase):
        return HandlerResult("ignored", False)
    purchase.payment_started_at = purchase.payment_started_at or timezone.now()
    purchase.save(update_fields=["payment_started_at", "updated_at"])
    return HandlerResult("processing_noted", False)


def _failed(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    purchase = _locked(event)
    if purchase is None or purchase.status != PurchaseStatus.PENDING or not _is_current(event, purchase):
        return HandlerResult("ignored", False)
    purchase.payment_started_at = None
    purchase.save(update_fields=["payment_started_at", "updated_at"])
    notify(
        purchase.buyer_id,
        "payment.failed",
        body=f"Your payment for {title_of(purchase)} failed. You can try again from the listing.",
        payload={"purchase_id": str(purchase.pk)},
        path=f"/marketplace/{purchase.listing_id}",
        dedupe_key=f"payment.failed:{event.id}",
    )
    return HandlerResult("failed_applied", True)


def _returned(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    """A bank return or a lost card dispute after the sale: undo both entries and end the access (MKT-A9)."""
    purchase, charge_id = _locked(event), str(event.data.get("charge_id") or "")
    if purchase is None or not charge_id or purchase.charge_id != charge_id or purchase.status not in USABLE:
        return HandlerResult("ignored", False)
    for entry in ledger.entries_for_keys(entry_keys(purchase.pk)):
        ledger.reverse(entry, idempotency_key=f"mkt-return:{entry.pk}", reason="The buyer's payment was returned")
    purchase.status, purchase.access_revoked_at = PurchaseStatus.REFUNDED, timezone.now()
    purchase.save(update_fields=["status", "access_revoked_at", "updated_at"])
    notify(
        purchase.buyer_id,
        "payment.returned",
        body=f"Your payment for {title_of(purchase)} was returned, so your access has ended. You can buy it again.",
        payload={"purchase_id": str(purchase.pk)},
        path=f"/marketplace/{purchase.listing_id}",
        dedupe_key=f"payment.returned:{event.id}",
    )
    audit.record(
        actor=None,
        action="marketplace.purchase_payment_returned",
        target_type="agent_purchase",
        target_id=purchase.pk,
        data={"amount_minor": purchase.amount_minor},
    )
    return HandlerResult("returned_reversed", True)


_HANDLERS = {
    "payment_request.succeeded": _succeeded,
    "payment_request.processing": _processing,
    "payment_request.failed": _failed,
    "payment_request.returned": _returned,
}


def handle_payment(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    handler = _HANDLERS.get(event.type)
    return handler(event, record) if handler else HandlerResult("ignored", False)


def expire_pending() -> int:
    """Daily (beat): close checkouts nobody paid within a week. A bank debit on its way keeps its purchase open."""
    limit = timezone.now() - timedelta(days=c.CHECKOUT_EXPIRY_DAYS)
    return Purchase.objects.filter(
        status=PurchaseStatus.PENDING, checkout_at__lt=limit, payment_started_at__isnull=True
    ).update(status=PurchaseStatus.EXPIRED, checkout_url="", updated_at=timezone.now())
