"""MKT-F10 refunds: MKT-T76 to T83 of docs/17-mkt/tests/README.md."""

import threading
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone

from crowdraise.accounts.models import Role, User
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import retries
from crowdraise.funding.models import MoneyRetryRequest
from crowdraise.ledger.models import JournalEntry
from crowdraise.marketplace import downloads, refunds, seller_payouts
from crowdraise.marketplace.models import AgentRun, MarketplaceRefund, Purchase
from crowdraise.marketplace.tests.support import (
    PURCHASES,
    bought,
    buy,
    client_for,
    error,
    make_buyer,
    make_user,
    on_sale,
    onboard,
    portable_on_sale,
    provider_calls,
    reviewer,
    settle,
)
from crowdraise.marketplace.tests.test_purchases import balance, payable, told
from crowdraise.payments import webhooks
from crowdraise.payments.testing import _send, fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


@pytest.fixture
def owned(charging: Any, dcc: Any) -> Purchase:
    return bought(make_buyer(), portable_on_sale(), dcc)


def ask(purchase: Purchase, user: User | None = None, key: str = "", **body: Any) -> Any:
    return client_for(user or purchase.buyer).post(
        f"{PURCHASES}/{purchase.pk}/refund",
        {"reason": "Not what I need.", **body},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


def test_mkt_t76_unused_purchase(owned: Purchase, dcc: Any) -> None:
    cost = owned.processing_cost_minor
    with dcc(execute=True):
        body = ask(owned).json()
    assert (body["status"], body["amount_minor"]) == ("succeeded", 4900)
    owned.refresh_from_db()
    assert owned.status == "refunded" and owned.access_revoked_at
    # the sale is undone, the processing cost stays with the platform
    assert (payable(owned.listing), balance("provider_clearing")) == (0, 0)
    assert (balance("platform_fees"), balance("processing_costs")) == (-cost, cost)
    (call,) = provider_calls("refund")
    assert (call["amount_minor"], call["source_financial_account_id"]) == (4900, None)
    error(client_for(owned.buyer).get(f"{PURCHASES}/{owned.pk}/download"), 404, "not_found")
    assert told("purchase.refunded") == {str(owned.buyer_id), str(owned.listing.seller_id)}
    assert OutboxEvent.objects.get(type="purchase.refunded").payload["cause"] == "buyer_request"
    again = buy(owned.buyer, owned.listing)
    assert again.status_code == 200 and again.json()["purchase_id"] != str(owned.pk)


def test_mkt_t77_portable_rules(owned: Purchase) -> None:
    Purchase.objects.filter(pk=owned.pk).update(refundable_until=timezone.now() - timedelta(minutes=1))
    assert error(ask(owned), 409, "refund_not_allowed") == {"reason": "window"}
    Purchase.objects.filter(pk=owned.pk).update(refundable_until=timezone.now() + timedelta(days=1))
    downloads.download(owned.buyer, owned.pk)
    assert error(ask(owned), 409, "refund_not_allowed") == {"reason": "downloaded"}
    assert not MarketplaceRefund.objects.exists()


@pytest.mark.parametrize(
    ("status", "reason"), [("succeeded", "used"), ("queued", "active_run"), ("running", "active_run"), ("failed", "")]
)
def test_mkt_t77_t78_hosted_rules(status: str, reason: str, charging: Any, dcc: Any) -> None:
    purchase = bought(make_buyer(), on_sale(), dcc)
    AgentRun.objects.create(purchase=purchase, listing_version=purchase.listing_version, inputs={}, status=status)
    if reason:
        assert error(ask(purchase), 409, "refund_not_allowed") == {"reason": reason}
    else:
        assert ask(purchase).json()["status"] == "succeeded"


def test_mkt_t79_seller_already_paid(owned: Purchase, dcc: Any) -> None:
    onboard(owned.listing.seller, dcc)
    settle(dcc, seller_payouts.pay_sellers)
    ask(owned)
    assert payable(owned.listing) == -4410
    body = client_for(owned.listing.seller).get("/api/v1/marketplace/seller/earnings").json()
    assert body["totals"][0]["pending_minor"] == -4410
    bought(make_buyer(), owned.listing, dcc)
    assert payable(owned.listing) == 0


def test_mkt_t80_free_purchase(dcc: Any) -> None:
    purchase = bought(make_buyer(), on_sale(), dcc)
    assert purchase.amount_minor == 0
    assert ask(purchase).json()["status"] == "succeeded"
    purchase.refresh_from_db()
    assert purchase.status == "refunded" and not provider_calls("refund") and not JournalEntry.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_mkt_t81_download_against_refund(owned: Purchase) -> None:
    results: list[str] = []

    def run(fn: Any, *args: Any) -> None:
        try:
            fn(owned.buyer, owned.pk, *args)
            results.append(fn.__name__)
        except DomainError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [
        threading.Thread(target=run, args=(downloads.download,)),
        threading.Thread(target=run, args=(refunds.request_refund, "Not needed.")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) in (["download", "refund_not_allowed"], ["not_found", "request_refund"])


def test_mkt_t82_provider_fails_twice(owned: Purchase, dcc: Any) -> None:
    fake_payments.fail_next("refund", times=2)
    with dcc(execute=True):
        assert ask(owned).json()["status"] == "pending"
    request = MoneyRetryRequest.objects.get()
    assert (request.kind, request.ref_type) == ("refund", "marketplace_refund")
    assert retries.amount_of(request) == (4900, "USD")
    error(client_for(owned.buyer).get(f"{PURCHASES}/{owned.pk}/download"), 404, "not_found")
    assert payable(owned.listing) == 4410  # nothing is undone before the money moved
    assert ask(owned).json()["status"] == "pending" and MoneyRetryRequest.objects.count() == 1
    settle(dcc, retries.confirm, request, actor=reviewer(), reason="The provider is back.")
    refund = MarketplaceRefund.objects.get()
    assert refund.status == "succeeded" and payable(owned.listing) == 0
    entries = JournalEntry.objects.count()
    with dcc(execute=True):
        sent = _send("refund.succeeded", {"id": refund.provider_ref, "status": "succeeded"})
    assert sent.delivered_status == 200 and webhooks is not None
    assert JournalEntry.objects.count() == entries and OutboxEvent.objects.filter(type="purchase.refunded").count() == 1


def test_mkt_t82_one_failure_is_retried(owned: Purchase, dcc: Any) -> None:
    fake_payments.fail_after("refund")  # the money moved, the answer was lost
    settle(dcc, ask, owned)
    assert MarketplaceRefund.objects.get().status == "succeeded"
    assert len({call["idempotency_key"] for call in provider_calls("refund")}) == 1
    assert balance("provider_clearing") == 0


def test_mkt_t82_late_webhook_finishes_it(owned: Purchase, dcc: Any) -> None:
    fake_payments.fail_next("refund", times=2)
    settle(dcc, ask, owned)
    MarketplaceRefund.objects.update(provider_ref="re_late")
    for _ in range(2):
        with dcc(execute=True):
            _send("refund.succeeded", {"id": "re_late", "status": "succeeded"})
    assert MarketplaceRefund.objects.get().status == "succeeded" and payable(owned.listing) == 0
    assert MoneyRetryRequest.objects.get().status == "cancelled"


def test_mkt_t83_repeat_and_stranger(owned: Purchase) -> None:
    key = uuid.uuid4().hex
    first, second, third = ask(owned, key=key), ask(owned, key=key), ask(owned)
    assert first.json() == second.json() and third.json()["refund_id"] == first.json()["refund_id"]
    assert len(provider_calls("refund")) == 1
    for user in (make_user(), owned.listing.seller, make_buyer(Role.INVESTOR)):
        error(ask(owned, user), 404, "not_found")
    error(ask(owned, reason=""), 400, "validation_error")
    response = client_for(owned.buyer).post(f"{PURCHASES}/{owned.pk}/refund", {"reason": "No."}, format="json")
    error(response, 400, "idempotency_key_required")


def test_bank_return_while_a_refund_waits(owned: Purchase, dcc: Any) -> None:
    """The buyer's bank took the money back first: the refund must not pay them a second time."""
    fake_payments.fail_next("refund", times=2)
    settle(dcc, ask, owned)
    calls = len(provider_calls("refund"))
    settle(dcc, fake_payments.simulate_ach_return, owned.payment_request_ref)
    owned.refresh_from_db()
    assert owned.status == "refunded"
    settle(dcc, retries.confirm, MoneyRetryRequest.objects.get(), actor=reviewer(), reason="Try it again please.")
    assert MarketplaceRefund.objects.get().status == "succeeded" and len(provider_calls("refund")) == calls
    assert payable(owned.listing) == 0


def test_sweep_finds_lost_refunds(owned: Purchase, dcc: Any) -> None:
    Purchase.objects.filter(pk=owned.pk).update(access_revoked_at=timezone.now())
    refund = MarketplaceRefund.objects.create(purchase=owned, amount_minor=4900, cause="admin")
    assert settle(dcc, refunds.sweep_pending) == 0
    MarketplaceRefund.objects.filter(pk=refund.pk).update(updated_at=timezone.now() - timedelta(days=1))
    assert settle(dcc, refunds.sweep_pending) == 1
    refund.refresh_from_db()
    assert refund.status == "succeeded"


def test_purchase_detail(owned: Purchase, dcc: Any) -> None:
    client = client_for(owned.buyer)
    url = f"{PURCHASES}/{owned.pk}"
    body = client.get(url).json()
    assert (body["status"], body["has_access"], body["refund"], body["open_dispute_id"]) == ("paid", True, None, None)
    assert body["inputs_schema"]["properties"] and body["description"] and "system_prompt" not in str(body)
    error(client_for(owned.listing.seller).get(url), 404, "not_found")
    fake_payments.fail_next("refund", times=2)
    settle(dcc, ask, owned)
    body = client.get(url).json()
    assert (body["refund"]["status"], body["has_access"]) == ("pending", False)
