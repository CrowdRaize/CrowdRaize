"""MKT-F09 seller earnings and payouts: MKT-T67 to T75 of docs/17-mkt/tests/README.md."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
import time_machine
from django.db.models import Sum
from django.utils import timezone

from crowdraise import ledger
from crowdraise.accounts.models import Role, User
from crowdraise.distributions import payout_holds
from crowdraise.funding import retries
from crowdraise.funding.models import MoneyRetryRequest
from crowdraise.ledger.models import Posting
from crowdraise.marketplace import buying, refunds, seller_payouts
from crowdraise.marketplace.models import AgentListing, SellerPayout
from crowdraise.marketplace.tests.support import (
    bought,
    client_for,
    error,
    give_credits,
    make_buyer,
    make_user,
    on_sale,
    onboard,
    portable_on_sale,
    provider_calls,
    reviewer,
    settle,
)
from crowdraise.marketplace.tests.test_purchases import payable, told
from crowdraise.marketplace.tests.test_runs import answer, finished
from crowdraise.milestones import holds
from crowdraise.milestones.models import Payout, PayoutAccount
from crowdraise.payments.fake import change_platform_balance
from crowdraise.payments.state import FakeState
from crowdraise.payments.testing import fake_payments
from crowdraise.platform import providers

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
EARNINGS = "/api/v1/marketplace/seller/earnings"


@pytest.fixture
def seller() -> User:
    return make_buyer(Role.ENGINEER)  # a US engineer: money features are open


@pytest.fixture
def listing(seller: User, charging: Any) -> AgentListing:
    return on_sale(seller)


def earnings(user: User) -> dict[str, Any]:
    body: dict[str, Any] = client_for(user).get(EARNINGS).json()
    return body


def owe(seller: User, amount: int) -> None:
    """A balance without a sale, and the money for it at the provider."""
    change_platform_balance(FakeState(), "USD", amount)
    clearing = buying.platform_account("provider_clearing", "USD")
    lines = [(clearing, -amount), (seller_payouts.payable(seller.pk), amount)]
    ledger.post("marketplace_sale", ("test", seller.pk), lines, f"test:{seller.pk}:{amount}")


def weekly(dcc: Any) -> Any:
    return settle(dcc, seller_payouts.pay_sellers)


def test_mkt_t67_earnings_match_the_postings(seller: User, listing: AgentListing, dcc: Any) -> None:
    buyer = make_buyer()
    purchase = bought(buyer, listing, dcc)
    undone = bought(make_buyer(), listing, dcc)
    other = portable_on_sale(seller, price_minor=1000, title="Another")
    bought(buyer, other, dcc)
    give_credits(buyer, 1000)
    providers.get("llm").script("/v1/graphs/marketplace-agent", answer({"post": "Hello."}))
    assert finished(purchase, dcc).status == "succeeded"
    settle(dcc, refunds.request_refund, undone.buyer, undone.pk, "Not what I need.")
    body = earnings(seller)
    total = body["totals"][0]
    assert (total["gross_minor"], total["fees_minor"], total["refunded_minor"]) == (10900, 600, 4900)
    assert total["net_minor"] == 5400 == total["pending_minor"] == payable(listing)
    assert (total["paid_out_minor"], total["held_minor"]) == (0, 0)
    raw = Posting.objects.filter(account=seller_payouts.payable(seller.pk)).aggregate(total=Sum("amount_minor"))
    assert raw["total"] == total["net_minor"]
    rows = {row["title"]: row for row in body["listings"]}
    first, second = rows["Launch post writer"], rows["Another"]
    assert (first["gross_minor"], first["net_minor"], first["run_count"]) == (9900, 4500, 1)
    assert (second["gross_minor"], second["fees_minor"], second["net_minor"]) == (1000, 100, 900)
    error(client_for(make_user(Role.FOUNDER)).get(EARNINGS), 403, "forbidden_role")
    assert earnings(make_user())["totals"][0]["gross_minor"] == 0


def test_mkt_t68_weekly_run_twice(seller: User, listing: AgentListing, dcc: Any) -> None:
    onboard(seller, dcc)
    bought(make_buyer(), listing, dcc)
    assert [weekly(dcc), weekly(dcc)] == [1, 0]
    row = SellerPayout.objects.get()
    assert (row.status, row.amount_minor, row.period_start.weekday()) == ("transferred", 4410, 0)
    assert payable(listing) == 0
    (sent,) = provider_calls("transfer_from_platform")
    assert sent["idempotency_key"] == f"seller:{row.pk}" and sent["amount_minor"] == 4410
    payout = Payout.objects.get(source="seller_earning", source_id=row.pk)
    assert (payout.recipient_id, payout.status, payout.amount_minor) == (seller.pk, "sent", 4410)
    total = earnings(seller)["totals"][0]
    assert (total["paid_out_minor"], total["pending_minor"]) == (4410, 0)


def test_mkt_t69_minimum(seller: User, dcc: Any) -> None:
    onboard(seller, dcc)
    owe(seller, 999)
    assert weekly(dcc) == 0
    owe(seller, 1)
    assert weekly(dcc) == 1 and SellerPayout.objects.get().amount_minor == 1000


@pytest.mark.parametrize("why", ["no_account", "suspended", "bank_change", "hold"])
def test_mkt_t70_blocked_sellers(seller: User, why: str, dcc: Any) -> None:
    owe(seller, 5000)
    if why != "no_account":
        onboard(seller, dcc)
    if why == "suspended":
        User.objects.filter(pk=seller.pk).update(status="suspended")
    if why == "bank_change":
        account = PayoutAccount.objects.get(user=seller)
        holds.record_change(seller.pk, account.pk, "ba_old", "ba_new")
        assert told("payout_account.changed") == {str(seller.pk)}
    hold = None
    if why == "hold":
        hold = payout_holds.create(
            scope="user", target_id=seller.pk, source="admin", reason="Checking this account.", actor=reviewer()
        )
    assert weekly(dcc) == 0 and weekly(dcc) == 0
    assert not SellerPayout.objects.exists() and ledger.balance(seller_payouts.payable(seller.pk)) == 5000
    assert told("payout_account.needed") == ({str(seller.pk)} if why == "no_account" else set())
    if why == "no_account":
        onboard(seller, dcc)
    if why == "suspended":
        User.objects.filter(pk=seller.pk).update(status="active")
    if hold is not None:
        payout_holds.release(hold, actor=reviewer(), reason="Everything is fine.")
    later = timezone.now() + timedelta(days=7)
    with time_machine.travel(later, tick=True):
        assert weekly(dcc) == 1
    assert SellerPayout.objects.get().status == "transferred"


def test_mkt_t71_one_failure_is_retried(seller: User, dcc: Any) -> None:
    onboard(seller, dcc)
    owe(seller, 5000)
    fake_payments.fail_next("transfer_from_platform")
    weekly(dcc)
    row = SellerPayout.objects.get()
    assert row.status == "transferred" and not MoneyRetryRequest.objects.exists()
    assert ledger.balance(seller_payouts.payable(seller.pk)) == 0


def test_mkt_t71_two_failures_wait_for_an_admin(seller: User, dcc: Any) -> None:
    onboard(seller, dcc)
    owe(seller, 5000)
    fake_payments.fail_next("transfer_from_platform", times=2)
    weekly(dcc)
    row = SellerPayout.objects.get()
    request = MoneyRetryRequest.objects.get()
    assert (row.status, request.ref_type, request.kind) == ("failed", "seller_payout", "transfer")
    assert retries.amount_of(request) == (5000, "USD")
    owe(seller, 2000)
    with time_machine.travel(timezone.now() + timedelta(days=7), tick=True):
        weekly(dcc)  # the failed one isn't counted again
        assert sorted(SellerPayout.objects.values_list("amount_minor", flat=True)) == [2000, 5000]
        settle(dcc, retries.confirm, request, actor=reviewer(), reason="The provider is back.")
    row.refresh_from_db()
    assert row.status == "transferred" and ledger.balance(seller_payouts.payable(seller.pk)) == 0


def test_mkt_t72_lost_response(seller: User, dcc: Any) -> None:
    onboard(seller, dcc)
    owe(seller, 5000)
    fake_payments.fail_after("transfer_from_platform")
    weekly(dcc)
    keys = {call["idempotency_key"] for call in provider_calls("transfer_from_platform")}
    assert len(provider_calls("transfer_from_platform")) == 2 and len(keys) == 1
    assert SellerPayout.objects.get().status == "transferred"
    assert ledger.balance(seller_payouts.payable(seller.pk)) == 0


def test_mkt_t73_bank_payout_posts_nothing(seller: User, dcc: Any) -> None:
    onboard(seller, dcc)
    owe(seller, 5000)
    weekly(dcc)
    payout, before = Payout.objects.get(), Posting.objects.count()
    settle(dcc, fake_payments.simulate_payout_paid, payout.provider_ref)
    payout.refresh_from_db()
    assert payout.status == "paid" and Posting.objects.count() == before


def test_mkt_t74_paid_when_charging_is_off(seller: User, listing: AgentListing, charging: Any, dcc: Any) -> None:
    onboard(seller, dcc)
    bought(make_buyer(), listing, dcc)
    charging(False)
    assert weekly(dcc) == 1 and payable(listing) == 0


@pytest.mark.parametrize(("role", "kind"), [("engineer", "seller"), ("founder", "startup"), ("investor", "investor")])
def test_mkt_t75_onboarding(role: str, kind: str, dcc: Any) -> None:
    user = make_buyer(role)
    with dcc(execute=True):
        response = client_for(user).post("/api/v1/payouts/onboarding", HTTP_IDEMPOTENCY_KEY=f"onboard-{role}-1")
    assert response.status_code == 200, response.content
    assert provider_calls("create_connected_account")[-1]["kind"] == kind
    assert client_for(user).get("/api/v1/payouts/account").json()["status"] == "active"


def test_next_payout_is_the_coming_monday() -> None:
    monday = datetime(2027, 1, 4, 7, tzinfo=UTC)
    assert seller_payouts.next_payout_at(monday - timedelta(minutes=1)) == monday
    assert seller_payouts.next_payout_at(monday) == monday + timedelta(days=7)
    assert monday.date() == date(2027, 1, 4) and monday.weekday() == 0
