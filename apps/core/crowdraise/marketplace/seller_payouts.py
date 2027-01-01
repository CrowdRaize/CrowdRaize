"""What sellers earned and their weekly payout (MKT-F09). Every figure comes from postings.

Two steps, like a distribution (DIST-F06): a transfer from the platform to the seller's connected account, which posts
to the ledger, then MILE's bank payout, which posts nothing. Lock order: seller account, seller payout.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Sum
from django.utils import timezone

from crowdraise import ledger
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.distributions import constants as dc
from crowdraise.distributions.models import PayoutHold
from crowdraise.funding import retries
from crowdraise.ledger.models import LedgerAccount, Posting
from crowdraise.marketplace import buying
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import (
    AgentListing,
    Purchase,
    PurchaseStatus,
    SellerAccount,
    SellerPayout,
    SellerPayoutStatus,
)
from crowdraise.milestones import constants as mc
from crowdraise.milestones import payouts
from crowdraise.milestones.models import PayoutAccount
from crowdraise.notifications.services import notify
from crowdraise.payments.services import provider
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

OPEN = (SellerPayoutStatus.PENDING, SellerPayoutStatus.FAILED)  # fixed, but not in the ledger yet
PAYOUT_HOUR = 7


# --- Figures ------------------------------------------------------------------------------------------------------


def payable(seller_id: UUID, currency: str = c.CURRENCY) -> LedgerAccount:
    found: LedgerAccount = ledger.account("marketplace_payable", ("user", seller_id), currency)
    return found


def held(seller_id: UUID, currency: str = c.CURRENCY) -> int:
    """The seller's share of purchases in dispute (MKT-F13), also when it was paid out already. A refunded purchase
    has no share any more."""
    targets = PayoutHold.objects.filter(scope=dc.SCOPE_SELLER, status=dc.HOLD_ACTIVE).values("target_id")
    rows = Purchase.objects.filter(pk__in=targets, listing__seller_id=seller_id, currency=currency)
    total = rows.exclude(status=PurchaseStatus.REFUNDED).aggregate(total=Sum(F("amount_minor") - F("fee_minor")))
    return int(total["total"] or 0)


# A sale or a run touches the seller's account and the platform's fees in one entry; its reversal does too.
_BY_LISTING = """
SELECT pu.listing_id, e.reverses_id IS NOT NULL AS reversed, SUM(p.amount_minor), SUM(COALESCE(f.amount_minor, 0))
FROM ledger_posting p
JOIN ledger_journalentry e ON e.id = p.entry_id
LEFT JOIN ledger_posting f ON f.entry_id = e.id AND f.account_id = %s
LEFT JOIN marketplace_agentrun r ON e.ref_type = 'agent_run' AND r.id = e.ref_id
JOIN marketplace_purchase pu ON pu.id = COALESCE(r.purchase_id, e.ref_id)
WHERE p.account_id = %s AND e.ref_type IN ('purchase', 'agent_run')
GROUP BY 1, 2
"""


def _figures(rows: list[tuple[bool, int, int]]) -> dict[str, int]:
    gross = sum(net + fee for undone, net, fee in rows if not undone)
    refunded = -sum(net + fee for undone, net, fee in rows if undone)
    fees = sum(fee for _, _, fee in rows)  # a refund gives the platform's fee back too
    return {
        "gross_minor": gross,
        "fees_minor": fees,
        "refunded_minor": refunded,
        "net_minor": gross - refunded - fees,
    }


def next_payout_at(now: datetime | None = None) -> datetime:
    now = (now or timezone.now()).astimezone(UTC)
    monday = (now - timedelta(days=now.weekday())).replace(hour=PAYOUT_HOUR, minute=0, second=0, microsecond=0)
    return monday if monday > now else monday + timedelta(days=7)


def earnings(seller: User) -> dict[str, Any]:
    account, fees = payable(seller.pk), buying.platform_account("platform_fees", c.CURRENCY)
    with connection.cursor() as cursor:
        cursor.execute(_BY_LISTING, [fees.pk, account.pk])
        found = cursor.fetchall()
    per_listing: dict[UUID, list[tuple[bool, int, int]]] = defaultdict(list)
    for listing_id, undone, net, fee in found:
        per_listing[listing_id].append((undone, int(net), int(fee)))
    titles = dict(AgentListing.objects.filter(seller=seller).values_list("pk", "title"))
    runs = dict(AgentListing.objects.filter(seller=seller).values_list("pk", "run_count"))
    total = _figures([row for rows in per_listing.values() for row in rows])
    paid = Posting.objects.filter(account=account, entry__ref_type=c.REF_PAYOUT).aggregate(total=Sum("amount_minor"))
    paid_out, kept = -int(paid["total"] or 0), held(seller.pk)
    return {
        "totals": [
            {
                "currency": c.CURRENCY,
                **total,
                "paid_out_minor": paid_out,
                "held_minor": kept,
                "pending_minor": total["net_minor"] - paid_out - kept,
            }
        ],
        "listings": [
            {
                "listing_id": pk,
                "title": title,
                "currency": c.CURRENCY,
                "run_count": runs[pk],
                **_figures(per_listing.get(pk, [])),
            }
            for pk, title in sorted(titles.items(), key=lambda item: item[1].casefold())
        ],
        "next_payout_at": next_payout_at(),
        "min_payout_minor": settings.MKT_MIN_PAYOUT_MINOR,
    }


# --- The weekly run -----------------------------------------------------------------------------------------------


def _lock(seller_id: UUID, currency: str) -> None:
    rows = SellerAccount.objects.select_for_update().filter(seller_id=seller_id, currency=currency)
    if rows.first() is None:
        try:
            with transaction.atomic():
                SellerAccount.objects.create(seller_id=seller_id, currency=currency)
        except IntegrityError:
            pass
        rows.get()


def pay_sellers(now: datetime | None = None) -> int:
    """Weekly (beat). Creates at most one payout per seller and week; running it again pays nobody twice. Returns how
    many were created."""
    day = (now or timezone.now()).astimezone(UTC).date()
    monday = day - timedelta(days=day.weekday())
    for pk in SellerPayout.objects.filter(status=SellerPayoutStatus.PENDING).values_list("pk", flat=True):
        _enqueue(pk)  # its task was lost, or something blocked it since
    owed = (
        Posting.objects.filter(account__kind="marketplace_payable", account__owner_type="user")
        .values("account__owner_id", "account__currency")
        .annotate(total=Sum("amount_minor"))
        .filter(total__gte=settings.MKT_MIN_PAYOUT_MINOR)
    )
    created = 0
    for row in list(owed):
        seller_id = row["account__owner_id"]
        assert seller_id is not None  # noqa: S101 - a user's account has an owner (a database check)
        try:
            created += _plan(seller_id, row["account__currency"], monday)
        except Exception:  # one seller's problem must not stop the others
            logger.exception("marketplace.seller_payout_plan_failed", seller_id=str(seller_id))
    return created


@transaction.atomic
def _plan(seller_id: UUID, currency: str, monday: date) -> bool:
    _lock(seller_id, currency)
    mine = SellerPayout.objects.filter(seller_id=seller_id, currency=currency)
    if mine.filter(period_start=monday).exists():
        return False
    on_the_way = int(mine.filter(status__in=OPEN).aggregate(total=Sum("amount_minor"))["total"] or 0)
    amount = int(ledger.balance(payable(seller_id, currency))) - held(seller_id, currency) - on_the_way
    if amount < settings.MKT_MIN_PAYOUT_MINOR:
        return False
    seller = User.objects.get(pk=seller_id)
    reasons = payouts.blockers(seller, None)
    if reasons:
        if mc.WAIT_NO_ACTIVE_PAYOUT_ACCOUNT in reasons:
            _ask_for_account(seller_id, monday)
        logger.info("marketplace.seller_payout_blocked", seller_id=str(seller_id), reason=reasons[0])
        return False
    row = SellerPayout.objects.create(seller=seller, currency=currency, period_start=monday, amount_minor=amount)
    _enqueue(row.pk)
    return True


def _ask_for_account(seller_id: UUID, monday: date) -> None:
    notify(
        seller_id,
        "payout_account.needed",
        body="Your agents have earned money. Set up your payout account to receive it.",
        path=mc.PAYOUT_SETTINGS_PATH,
        dedupe_key=f"payout_account.needed:seller:{seller_id}:{monday:%Y-%m}",  # once a month
    )


def _enqueue(payout_id: UUID, *, countdown: int = 0) -> None:
    from crowdraise.marketplace.tasks import seller_transfer_task

    transaction.on_commit(lambda: seller_transfer_task.apply_async(args=(str(payout_id),), countdown=countdown))


# --- One transfer ---------------------------------------------------------------------------------------------------


def _call(row: SellerPayout) -> tuple[str, str, bool]:
    """Returns `(ref, error, definite)`; an empty error means the money moved. A definite failure moved nothing, so
    the next try is a new request; after an unclear one the same key is used again."""
    account = PayoutAccount.objects.get(user_id=row.seller_id)
    suffix = f"#r{row.key_version}" if row.key_version else ""
    try:
        result = provider().transfer_from_platform(
            connected_account_id=account.provider_account_id,
            amount_minor=row.amount_minor,
            currency=row.currency,
            transfer_group=f"seller_payout_{row.pk}",
            idempotency_key=f"seller:{row.pk}{suffix}",
        )
    except ProviderUnavailable:
        return "", "provider_unavailable", False
    except ProviderError as exc:
        return "", (str(exc) or "provider_error")[:50], False
    except DomainError as exc:
        return "", exc.code[:50], True
    if result.status != "succeeded":
        return "", (result.failure_code or "failed")[:50], True
    return result.id, "", True


def send(payout_id: Any, *, automatic: bool = True) -> bool:
    """One attempt; True when the money moved, now or before. `automatic=False` is an Admin-confirmed try."""
    row = SellerPayout.objects.select_related("seller").filter(pk=payout_id).first()
    if row is None:
        return False
    if row.status == SellerPayoutStatus.TRANSFERRED:
        return True
    if automatic and row.status == SellerPayoutStatus.FAILED:
        return False
    reasons = payouts.blockers(row.seller, None)
    if reasons:  # stays as it is; the next weekly run tries a pending one again
        SellerPayout.objects.filter(pk=row.pk).update(last_error=reasons[0][:200], updated_at=timezone.now())
        return False
    ref, error, definite = _call(row)
    with transaction.atomic():
        locked = SellerPayout.objects.select_for_update().get(pk=row.pk)
        if locked.status == SellerPayoutStatus.TRANSFERRED:
            return True
        if error:
            _failed(locked, error, definite=definite, automatic=automatic)
        else:
            _sent(locked, ref)
    return not error


def _sent(row: SellerPayout, ref: str) -> None:
    ledger.post(
        "transfer_out",
        (c.REF_PAYOUT, row.pk),
        [
            (payable(row.seller_id, row.currency), -row.amount_minor),
            (buying.platform_account("provider_clearing", row.currency), row.amount_minor),
        ],
        f"seller-out:{row.pk}",
        memo="Marketplace earnings",
    )
    row.status, row.transfer_ref, row.transferred_at = SellerPayoutStatus.TRANSFERRED, ref, timezone.now()
    row.attempts, row.last_error = 0, ""
    row.save()
    payout = payouts.ensure_for_source(
        mc.SOURCE_SELLER_EARNING,
        row.pk,
        row.seller_id,
        row.amount_minor,
        row.currency,
        f"payout:seller_earning:{row.pk}",
    )
    payouts.enqueue_send(payout.pk)
    retries.cancel_open("transfer", row.pk)
    audit.record(
        actor=None,
        action="marketplace.seller_paid",
        target_type="seller_payout",
        target_id=row.pk,
        data={"amount_minor": row.amount_minor, "provider_ref": ref},
    )


def _failed(row: SellerPayout, error: str, *, definite: bool, automatic: bool) -> None:
    row.attempts += 1
    row.last_error = error
    row.key_version += int(definite)
    again = automatic and row.attempts < c.AUTO_ATTEMPTS
    row.status = SellerPayoutStatus.PENDING if again else SellerPayoutStatus.FAILED
    row.save()
    if again:
        _enqueue(row.pk, countdown=settings.MONEY_RETRY_DELAY_SECONDS)
    elif automatic:
        retries.request_retry("transfer", c.REF_PAYOUT, row.pk, contract_id=None, error=error)
    logger.warning("marketplace.seller_transfer_failed", seller_payout_id=str(row.pk), error=error)


def retry(request: Any) -> bool:
    """`retries` executor: one Admin-confirmed attempt."""
    return send(request.ref_id, automatic=False)


def last_error(payout_id: Any) -> str:
    return SellerPayout.objects.filter(pk=payout_id).values_list("last_error", flat=True).first() or ""


def retry_amount(payout_id: Any) -> tuple[int, str] | None:
    return SellerPayout.objects.filter(pk=payout_id).values_list("amount_minor", "currency").first()
