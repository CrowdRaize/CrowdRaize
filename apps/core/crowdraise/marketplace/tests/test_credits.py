"""MKT-F06 prepaid credits: MKT-T37 to T46 of docs/17-mkt/tests/README.md."""

import threading
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection, transaction
from django.utils import timezone
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from hypothesis.extra.django import TestCase

from crowdraise import ledger
from crowdraise.accounts.models import User
from crowdraise.ledger.models import JournalEntry, Posting
from crowdraise.marketplace import buying, credits
from crowdraise.marketplace.models import CreditReservation, CreditTopUp
from crowdraise.marketplace.tests.support import client_for, error, give_credits, make_buyer, make_user
from crowdraise.payments import webhooks
from crowdraise.payments.testing import fake_payments
from crowdraise.payments.types import ProviderEvent
from crowdraise.platform.errors import DomainError
from crowdraise.poc import quotas
from crowdraise.poc.tests.factories import make_startup as poc_startup

URL = "/api/v1/marketplace/credits"
django_db = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


@pytest.fixture
def buyer() -> User:
    return make_buyer()


def top_up(user: User, amount: Any, key: str = "", **body: Any) -> Any:
    data = {"amount_minor": amount, **body}
    return client_for(user).post(f"{URL}/top-up", data, format="json", HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex)


def paid(user: User, amount: int, dcc: Any) -> CreditTopUp:
    response = top_up(user, amount)
    assert response.status_code == 200, response.content
    row = CreditTopUp.objects.get(pk=response.json()["top_up_id"])
    with dcc(execute=True):
        fake_payments.simulate_success(row.payment_request_ref)
    row.refresh_from_db()
    assert row.status == "paid"
    return row


def replay(row: CreditTopUp) -> None:
    """The same charge again, in a new event."""
    row.refresh_from_db()
    data = {
        "payment_request_id": row.payment_request_ref,
        "amount_minor": row.amount_minor,
        "currency": "USD",
        "charge_id": row.charge_id,
        "metadata": {"kind": "marketplace_credit", "top_up_id": str(row.pk)},
    }
    webhooks.process(ProviderEvent("evt_again", "payment_request.succeeded", timezone.now(), data), b"{}")


def shown(user: User) -> tuple[int, int, int]:
    row = client_for(user).get(URL).json()["balances"][0]
    return row["amount_minor"], row["reserved_minor"], row["available_minor"]


@pytest.mark.django_db
@pytest.mark.usefixtures("fund_env")
class TestTopUps:
    def test_mkt_t37_top_up(self, buyer: User, charging: Any, dcc: Any) -> None:
        response = top_up(buyer, 2000, "once")
        assert top_up(buyer, 2000, "once").json() == response.json() and CreditTopUp.objects.count() == 1
        row = CreditTopUp.objects.get()
        assert shown(buyer) == (0, 0, 0)
        with dcc(execute=True):
            fake_payments.simulate_success(row.payment_request_ref)
            replay(row)
        assert shown(buyer) == (2000, 0, 2000)
        row.refresh_from_db()
        platform = {
            k: ledger.balance(buying.platform_account(k, "USD")) for k in ("provider_clearing", "platform_fees")
        }
        assert platform == {"provider_clearing": -2000, "platform_fees": -row.processing_cost_minor}
        history = client_for(buyer).get(f"{URL}/history").json()["results"]
        assert [(h["type"], h["amount_minor"], h["is_reversal"]) for h in history] == [("top_up", 2000, False)]
        assert client_for(make_buyer()).get(f"{URL}/history").json()["results"] == []

    @pytest.mark.parametrize("amount", [499, 100_001, "x", None])
    def test_mkt_t38_bad_amounts(self, buyer: User, charging: Any, amount: Any) -> None:
        assert list(error(top_up(buyer, amount), 400, "validation_error")["fields"]) == ["amount_minor"]

    def test_mkt_t38_limits_and_currency(self, buyer: User, charging: Any) -> None:
        for amount in (500, 100_000):
            assert top_up(buyer, amount).status_code == 200
        assert list(error(top_up(buyer, 500, currency="EUR"), 400, "validation_error")["fields"]) == ["currency"]

    def test_mkt_t39_charging_off(self, buyer: User, charging: Any) -> None:
        give_credits(buyer, 700)
        charging(False)
        error(top_up(buyer, 2000), 409, "charging_disabled")
        body = client_for(buyer).get(URL).json()
        assert body["charging_enabled"] is False and body["balances"][0]["amount_minor"] == 700

    def test_mkt_t42_returned_after_spending(self, buyer: User, charging: Any, dcc: Any) -> None:
        row = paid(buyer, 2000, dcc)
        reservation = credits.reserve(buyer.pk, "USD", 1500, "test", uuid.uuid4())
        credits.capture(reservation, [(buying.platform_account("platform_fees", "USD"), 1500)], key="t42")
        with dcc(execute=True):
            fake_payments.simulate_ach_return(row.payment_request_ref)
        assert shown(buyer) == (-1500, 0, -1500)
        with pytest.raises(DomainError) as caught:
            credits.reserve(buyer.pk, "USD", 1, "test", uuid.uuid4())
        assert (caught.value.code, caught.value.status) == ("insufficient_credits", 402)
        row.refresh_from_db()
        assert row.status == "reversed"

    def test_mkt_f06_failed_expired_and_late_payments(self, buyer: User, charging: Any, dcc: Any) -> None:
        row = CreditTopUp.objects.get(pk=top_up(buyer, 900).json()["top_up_id"])
        with dcc(execute=True):
            fake_payments.simulate_failure(row.payment_request_ref)
        row.refresh_from_db()
        assert row.status == "failed"
        late = CreditTopUp.objects.get(pk=top_up(buyer, 800).json()["top_up_id"])
        CreditTopUp.objects.filter(pk=late.pk).update(created_at=timezone.now() - timedelta(days=8))
        assert (credits.expire_pending(), credits.expire_pending()) == (1, 0)
        with dcc(execute=True):
            fake_payments.simulate_success(late.payment_request_ref)
        assert shown(buyer)[0] == 800

    def test_mkt_f06_country_rules_and_sign_in(self, charging: Any) -> None:
        error(top_up(make_user(), 2000), 403, "country_required")
        error(client_for(None).get(URL), 401, "unauthenticated")


@pytest.mark.django_db
def test_mkt_t41_capture_and_cancel_twice(buyer: User) -> None:
    give_credits(buyer, 1000)
    first = credits.reserve(buyer.pk, "USD", 400, "test", uuid.uuid4())
    second = credits.reserve(buyer.pk, "USD", 600, "test", uuid.uuid4())
    assert shown(buyer) == (1000, 1000, 0)
    lines = [(buying.platform_account("platform_fees", "USD"), 400)]
    assert credits.capture(first, lines, key="t41") is not None
    assert credits.capture(first, lines, key="t41") is None
    credits.cancel(first)
    for _ in range(2):
        credits.cancel(second)
    assert credits.capture(second, lines, key="t41b") is None
    assert shown(buyer) == (600, 0, 600)
    assert JournalEntry.objects.filter(kind="credit_spend").count() == 1


@pytest.mark.django_db(transaction=True)
def test_mkt_t40_concurrent_reservations_never_overspend() -> None:
    user = make_buyer()
    give_credits(user, 1000)
    barrier, results = threading.Barrier(10), []

    def run() -> None:
        try:
            barrier.wait()
            credits.reserve(user.pk, "USD", 300, "test", uuid.uuid4())
            results.append("ok")
        except DomainError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(results) == ["insufficient_credits"] * 7 + ["ok"] * 3
    assert credits.available(user.pk) == 100


# --- PoC credits ------------------------------------------------------------------------------------------------------


@pytest.fixture
def poc(monkeypatch: pytest.MonkeyPatch) -> Any:
    from crowdraise.poc.models import PocSite

    monkeypatch.setenv("POC_GENERATIONS_PER_DAY", "0")
    monkeypatch.setenv("POC_AI_EDITS_PER_MONTH", "0")
    monkeypatch.setattr(quotas, "_credit_spender", credits.spend_poc)  # other tests clear the slot
    monkeypatch.setattr(quotas, "_credit_refund", credits.refund_poc)
    owner, startup = poc_startup()
    return owner, PocSite.objects.create(startup=startup, poc_id=uuid.uuid4().hex[:10], template="marketplace")


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["spec_generation", "ai_edit"])
def test_mkt_t43_poc_spends_and_gives_back(poc: Any, charging: Any, kind: str) -> None:
    owner, site = poc
    give_credits(owner, 250)
    first = quotas.check_and_consume(owner, site, kind)
    quotas.check_and_consume(owner, site, kind)
    assert credits.available(owner.pk) == 50
    first.refund()
    first.refund()
    assert credits.available(owner.pk) == 150
    assert ledger.balance(buying.platform_account("platform_fees", "USD")) == 100


@pytest.mark.django_db
def test_mkt_t44_poc_rollback_leaves_no_entry(poc: Any, charging: Any) -> None:
    owner, site = poc
    give_credits(owner, 250)
    with pytest.raises(RuntimeError), transaction.atomic():
        quotas.check_and_consume(owner, site, "ai_edit")
        raise RuntimeError
    assert credits.available(owner.pk) == 250 and not JournalEntry.objects.filter(kind="credit_spend").exists()


@pytest.mark.django_db
def test_mkt_t45_poc_without_credit_and_without_charging(poc: Any, charging: Any) -> None:
    owner, site = poc
    give_credits(owner, 99)
    with pytest.raises(DomainError) as caught:
        quotas.check_and_consume(owner, site, "ai_edit")
    assert caught.value.code == "insufficient_credits"
    assert caught.value.details == {"available_minor": 99, "needed_minor": 100, "currency": "USD"}
    give_credits(owner, 500)
    charging(False)
    with pytest.raises(DomainError) as caught:
        quotas.check_and_consume(owner, site, "ai_edit")
    assert caught.value.code == "poc_quota_exceeded" and credits.available(owner.pk) == 599


class TestBalances(TestCase):
    @hypothesis_settings(max_examples=40, deadline=None)
    @given(
        st.lists(st.tuples(st.sampled_from(["add", "reserve", "capture", "cancel"]), st.integers(1, 900)), max_size=25)
    )
    def test_mkt_t46_balance_equals_postings_and_stays_positive(self, steps: list[tuple[str, int]]) -> None:
        user = make_buyer()
        total = 0
        open_rows: list[CreditReservation] = []
        for action, amount in steps:
            if action == "add":
                give_credits(user, amount)
                total += amount
            elif action == "reserve":
                left = total - sum(r.amount_minor for r in open_rows)
                try:
                    open_rows.append(credits.reserve(user.pk, "USD", amount, "test", uuid.uuid4()))
                    assert amount <= left
                except DomainError:
                    assert amount > left
            elif open_rows:
                row = open_rows.pop(amount % len(open_rows))
                if action == "capture":
                    fees = buying.platform_account("platform_fees", "USD")
                    credits.capture(row, [(fees, row.amount_minor)], key=f"t46:{row.pk}")
                    total -= row.amount_minor
                else:
                    credits.cancel(row)
            held = sum(r.amount_minor for r in open_rows)
            assert credits.available(user.pk) == total - held >= 0
        postings = Posting.objects.filter(account=credits.account(user.pk)).values_list("amount_minor", flat=True)
        assert sum(postings) == total
