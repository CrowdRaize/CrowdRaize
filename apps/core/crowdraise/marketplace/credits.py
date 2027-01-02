"""Prepaid credits (MKT-F06). The balance is the sum of the postings on `user_credits`; nothing is cached.

Lock order: purchase, credit account, reservation, run. Everything that spends locks the `CreditAccount` row first.
"""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import QuerySet, Sum
from django.utils import timezone

from crowdraise import ledger
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.ledger.models import JournalEntry, LedgerAccount, Posting
from crowdraise.marketplace import browse, buying
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import CreditAccount, CreditReservation, CreditTopUp, ReservationStatus, TopUpStatus
from crowdraise.notifications.services import notify
from crowdraise.onboarding.eligibility import assert_financial_eligible
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.services import provider
from crowdraise.payments.types import ProviderEvent
from crowdraise.payments.webhooks import HandlerResult, uuid_or_none
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

CREDITS_PATH = "/marketplace/credits"


# --- Balance ------------------------------------------------------------------------------------------------------


def account(user_id: UUID, currency: str = c.CURRENCY) -> LedgerAccount:
    found: LedgerAccount = ledger.account("user_credits", ("user", user_id), currency)
    return found


def reserved(user_id: UUID, currency: str = c.CURRENCY) -> int:
    held = CreditReservation.objects.filter(user_id=user_id, currency=currency, status=ReservationStatus.HELD)
    return int(held.aggregate(total=Sum("amount_minor"))["total"] or 0)


def available(user_id: UUID, currency: str = c.CURRENCY) -> int:
    return int(ledger.balance(account(user_id, currency))) - reserved(user_id, currency)


def overview(user: User) -> dict[str, Any]:
    balance, held = int(ledger.balance(account(user.pk))), reserved(user.pk)
    return {
        "balances": [
            {
                "currency": c.CURRENCY,
                "amount_minor": balance,
                "reserved_minor": held,
                "available_minor": balance - held,
            }
        ],
        "charging_enabled": browse.charging_enabled(),
    }


def history(user: User) -> QuerySet[Posting]:
    return Posting.objects.filter(account=account(user.pk)).select_related("entry__reverses")


def lock(user_id: UUID, currency: str = c.CURRENCY) -> None:
    """Hold the user's credits until the surrounding transaction ends."""
    rows = CreditAccount.objects.select_for_update().filter(user_id=user_id, currency=currency)
    if rows.first() is None:
        try:
            with transaction.atomic():
                CreditAccount.objects.create(user_id=user_id, currency=currency)
        except IntegrityError:  # another request created it
            pass
        rows.get()


def _require(user_id: UUID, currency: str, amount_minor: int) -> None:
    left = available(user_id, currency)
    if left < amount_minor:
        raise DomainError(
            "insufficient_credits",
            "You don't have enough credits. Top up and try again.",
            402,
            {"available_minor": left, "needed_minor": amount_minor, "currency": currency},
        )


# --- Reserve, then capture or cancel --------------------------------------------------------------------------------


@transaction.atomic
def reserve(user_id: UUID, currency: str, amount_minor: int, ref_type: str, ref_id: UUID) -> CreditReservation:
    lock(user_id, currency)
    _require(user_id, currency, amount_minor)
    return CreditReservation.objects.create(
        user_id=user_id, currency=currency, amount_minor=amount_minor, ref_type=ref_type, ref_id=ref_id
    )


def _locked_reservation(reservation: CreditReservation) -> CreditReservation:
    lock(reservation.user_id, reservation.currency)
    return CreditReservation.objects.select_for_update().get(pk=reservation.pk)


@transaction.atomic
def capture(
    reservation: CreditReservation, lines: Sequence[tuple[LedgerAccount, int]], *, key: str, memo: str = ""
) -> JournalEntry | None:
    """Post the charge. `lines` are the other side of it. Returns None when it was captured or cancelled before."""
    row = _locked_reservation(reservation)
    if row.status != ReservationStatus.HELD:
        return None
    row.status = ReservationStatus.CAPTURED
    row.save(update_fields=["status", "updated_at"])
    entry: JournalEntry = ledger.post(
        "credit_spend",
        (row.ref_type, row.ref_id),
        [(account(row.user_id, row.currency), -row.amount_minor), *lines],
        key,
        memo=memo,
    )
    return entry


@transaction.atomic
def cancel(reservation: CreditReservation) -> None:
    row = _locked_reservation(reservation)
    if row.status == ReservationStatus.HELD:
        row.status = ReservationStatus.CANCELLED
        row.save(update_fields=["status", "updated_at"])


# --- Top-ups --------------------------------------------------------------------------------------------------------


def top_up(user: User, *, amount_minor: int, currency: str = c.CURRENCY) -> CreditTopUp:
    if not browse.charging_enabled():
        raise DomainError("charging_disabled", "Credits are not sold during the pilot. Runs are free.", 409)
    assert_financial_eligible(user)
    row = CreditTopUp.objects.create(user=user, amount_minor=amount_minor, currency=currency)
    try:
        cost = provider().estimate_processing_cost(amount_minor=amount_minor, currency=currency, method=buying.CARD)
        url = f"{settings.FRONTEND_BASE_URL}{CREDITS_PATH}"
        request = provider().create_payment_request(
            amount_minor=amount_minor,
            currency=currency,
            method=buying.CARD,
            metadata={"kind": c.CREDIT_KIND, "top_up_id": str(row.pk)},
            success_url=f"{url}?result=success",
            cancel_url=f"{url}?result=cancel",
            idempotency_key=f"mkt-credit:{row.pk}",
        )
    except (ProviderError, ProviderUnavailable) as exc:
        CreditTopUp.objects.filter(pk=row.pk).update(status=TopUpStatus.FAILED, updated_at=timezone.now())
        logger.warning("marketplace.top_up_failed", top_up_id=str(row.pk))
        raise DomainError("provider_unavailable", "Payments are unavailable right now. Try again.", 503) from exc
    row.payment_request_ref, row.checkout_url, row.processing_cost_minor = request.id, request.url, cost
    row.save(update_fields=["payment_request_ref", "checkout_url", "processing_cost_minor", "updated_at"])
    return row


def _keys(top_up_id: UUID) -> tuple[str, str]:
    return f"mkt-credit:{top_up_id}", f"mkt-credit-cost:{top_up_id}"


def _locked_top_up(event: ProviderEvent) -> CreditTopUp | None:
    pk = uuid_or_none((event.data.get("metadata") or {}).get("top_up_id"))
    return CreditTopUp.objects.select_for_update().filter(pk=pk).first() if pk else None


def _succeeded(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    row, charge_id = _locked_top_up(event), str(event.data.get("charge_id") or "")
    if row is None:
        return buying.park(record, "unmatched", "unknown_reference", charge_id)
    if charge_id and row.charge_id == charge_id:
        return HandlerResult("ignored", False)
    if row.charge_id or row.status in (TopUpStatus.PAID, TopUpStatus.REVERSED):
        return buying.park(record, "unmatched", "already_paid", charge_id)
    if event.data.get("amount_minor") != row.amount_minor:
        return buying.park(record, "mismatch", "amount_mismatch", charge_id)
    if str(event.data.get("currency") or "").upper() != row.currency:
        return buying.park(record, "mismatch", "currency_mismatch", charge_id)
    # Money that arrives after a failed try or after the link expired still buys the credits it was sent for.
    sale_key, cost_key = _keys(row.pk)
    ref = ("credit_top_up", row.pk)
    entry = ledger.post(
        "credit_topup",
        ref,
        [
            (buying.platform_account("provider_clearing", row.currency), -row.amount_minor),
            (account(row.user_id, row.currency), row.amount_minor),
        ],
        sale_key,
        memo="Marketplace credits",
    )
    buying.post_processing_cost(ref, row.processing_cost_minor, row.currency, cost_key)
    row.status, row.charge_id, row.paid_at, row.checkout_url = TopUpStatus.PAID, charge_id, timezone.now(), ""
    row.save()
    audit.record(
        actor=None,
        action="marketplace.credits_topped_up",
        target_type="credit_top_up",
        target_id=row.pk,
        data={"amount_minor": row.amount_minor},
    )
    return HandlerResult("credits_added", True, entry=entry)


def _failed(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    row = _locked_top_up(event)
    if row is None or row.status != TopUpStatus.PENDING:
        return HandlerResult("ignored", False)
    row.status = TopUpStatus.FAILED
    row.save(update_fields=["status", "updated_at"])
    notify(
        row.user_id,
        "payment.failed",
        body="Your payment for credits failed. You can try again.",
        payload={"top_up_id": str(row.pk)},
        path=CREDITS_PATH,
        dedupe_key=f"payment.failed:{event.id}",
    )
    return HandlerResult("failed_applied", True)


def _returned(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    """The credits may be spent already: then the balance goes below zero and nothing can be reserved (MKT-T42)."""
    row, charge_id = _locked_top_up(event), str(event.data.get("charge_id") or "")
    if row is None or not charge_id or row.charge_id != charge_id or row.status != TopUpStatus.PAID:
        return HandlerResult("ignored", False)
    for entry in ledger.entries_for_keys(_keys(row.pk)):
        ledger.reverse(entry, idempotency_key=f"mkt-return:{entry.pk}", reason="The payment for credits was returned")
    row.status = TopUpStatus.REVERSED
    row.save(update_fields=["status", "updated_at"])
    notify(
        row.user_id,
        "payment.returned",
        body="Your payment for credits was returned, so the credits were taken back.",
        payload={"top_up_id": str(row.pk)},
        path=CREDITS_PATH,
        dedupe_key=f"payment.returned:{event.id}",
    )
    audit.record(
        actor=None,
        action="marketplace.top_up_returned",
        target_type="credit_top_up",
        target_id=row.pk,
        data={"amount_minor": row.amount_minor},
    )
    return HandlerResult("returned_reversed", True)


_HANDLERS = {
    "payment_request.succeeded": _succeeded,
    "payment_request.failed": _failed,
    "payment_request.returned": _returned,
}


def handle_payment(event: ProviderEvent, record: PaymentEvent) -> HandlerResult:
    handler = _HANDLERS.get(event.type)
    return handler(event, record) if handler else HandlerResult("ignored", False)


def expire_pending() -> int:
    """Daily (beat): close links nobody paid within a week. A payment that still arrives is honoured."""
    limit = timezone.now() - timedelta(days=c.CHECKOUT_EXPIRY_DAYS)
    return CreditTopUp.objects.filter(status=TopUpStatus.PENDING, created_at__lt=limit).update(
        status=TopUpStatus.EXPIRED, checkout_url="", updated_at=timezone.now()
    )


# --- PoC credits (the slot of POC-F11) --------------------------------------------------------------------------------


@transaction.atomic
def spend_poc(user: User, *, kind: str, ref: UUID) -> str | None:
    """One PoC credit, paid in POC's own transaction: if that rolls back, the entry is gone too."""
    price = int(settings.POC_CREDIT_PRICES_MINOR[kind])
    if price <= 0:
        return None
    lock(user.pk)
    _require(user.pk, c.CURRENCY, price)
    entry = ledger.post(
        "credit_spend",
        ("poc_site", ref),
        [(account(user.pk), -price), (buying.platform_account("platform_fees", c.CURRENCY), price)],
        f"mkt-poc:{uuid.uuid4()}",
        memo=kind,
    )
    return str(entry.pk)


@transaction.atomic
def refund_poc(user: User, *, kind: str, ref: UUID) -> None:
    """Give back the user's latest unreturned credit of this kind and PoC."""
    lock(user.pk)
    entry = (
        JournalEntry.objects.filter(
            kind="credit_spend", ref_type="poc_site", ref_id=ref, memo=kind, postings__account=account(user.pk)
        )
        .filter(reversals__isnull=True)
        .order_by("-created_at", "-id")
        .first()
    )
    if entry is not None:
        ledger.reverse(entry, idempotency_key=f"mkt-poc-refund:{entry.pk}", reason="The PoC request failed")
