"""MKT-F13 purchase disputes: MKT-T84 to T90 and T92 of docs/17-mkt/tests/README.md."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.utils import timezone

from crowdraise import marketplace
from crowdraise.accounts.models import Role, User
from crowdraise.disputes.models import Dispute
from crowdraise.distributions.models import PayoutHold
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import retries
from crowdraise.funding.models import MoneyRetryRequest
from crowdraise.marketplace import downloads, seller_payouts
from crowdraise.marketplace.models import Purchase, PurchaseDecision, SellerPayout
from crowdraise.marketplace.tests.support import (
    bought,
    client_for,
    error,
    make_buyer,
    make_user,
    onboard,
    portable_on_sale,
    provider_calls,
    reviewer,
    settle,
)
from crowdraise.marketplace.tests.test_purchases import payable, told
from crowdraise.marketplace.tests.test_refunds import ask
from crowdraise.milestones.outcomes import OutcomePending
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
REASON = "The agent does not do what its page says."
DECISION = "The samples don't match the agent."


@pytest.fixture
def owned(charging: Any, dcc: Any) -> Purchase:
    return bought(make_buyer(), portable_on_sale(), dcc)


def dispute(purchase: Purchase, user: User | None = None, subject: str = "purchase") -> Any:
    return client_for(user or purchase.buyer).post(
        "/api/v1/disputes",
        {"subject_type": subject, "subject_id": str(purchase.pk), "reason": REASON},
        format="json",
        HTTP_IDEMPOTENCY_KEY=uuid.uuid4().hex,
    )


def raised(purchase: Purchase) -> Dispute:
    response = dispute(purchase)
    assert response.status_code == 201, response.content
    return Dispute.objects.get(pk=response.json()["id"])


def held(purchase: Purchase) -> int:
    body = client_for(purchase.listing.seller).get("/api/v1/marketplace/seller/earnings").json()
    amount: int = body["totals"][0]["held_minor"]
    return amount


def test_mkt_t84_buyer_raises(owned: Purchase) -> None:
    team, disputes_team = reviewer("marketplace"), reviewer("disputes")
    row = raised(owned)
    assert (row.purchase_id, row.other_party_id) == (owned.pk, owned.listing.seller_id)
    assert (row.contract_id, row.frozen_amount_minor, row.currency) == (None, 4410, "USD")
    hold = PayoutHold.objects.get()
    assert (hold.scope, hold.target_id, hold.dispute_id) == ("seller_payout", owned.pk, row.pk)
    assert held(owned) == 4410
    assert {str(owned.listing.seller_id), str(team.pk), str(disputes_team.pk)} <= told("dispute.raised")
    assert error(ask(owned), 409, "dispute_open") == {"dispute_id": str(row.pk)}


def test_mkt_t85_refused(owned: Purchase, dcc: Any) -> None:
    error(dispute(owned, owned.listing.seller), 404, "not_found")
    error(dispute(owned, make_user(Role.FOUNDER)), 404, "not_found")
    Purchase.objects.filter(pk=owned.pk).update(paid_at=timezone.now() - timedelta(days=15))
    error(dispute(owned), 422, "dispute_window_closed")
    Purchase.objects.filter(pk=owned.pk).update(paid_at=timezone.now())
    first = raised(owned)
    assert error(dispute(owned), 409, "dispute_already_open") == {"dispute_id": str(first.pk)}
    refunded = bought(make_buyer(), owned.listing, dcc)
    ask(refunded)
    error(dispute(refunded), 409, "purchase_refunded")


def test_mkt_t86_engineers(charging: Any, dcc: Any) -> None:
    purchase = bought(make_buyer(Role.ENGINEER), portable_on_sale(), dcc)
    error(dispute(purchase, subject="contract"), 403, "forbidden_role")
    assert dispute(purchase).status_code == 201


def test_mkt_t87_the_rest_is_paid(owned: Purchase, dcc: Any) -> None:
    onboard(owned.listing.seller, dcc)
    bought(make_buyer(), owned.listing, dcc)
    raised(owned)
    settle(dcc, seller_payouts.pay_sellers)
    assert SellerPayout.objects.get().amount_minor == 4410 and payable(owned.listing) == 4410


def test_mkt_t88_refund_after_download(owned: Purchase, dcc: Any) -> None:
    downloads.download(owned.buyer, owned.pk)
    row, admin = raised(owned), reviewer()
    for _ in range(2):
        decision = settle(dcc, marketplace.decide_purchase_dispute, row, outcome="refund", actor=admin, reason=DECISION)
        assert (decision.status, decision.outcome) == ("applied", "refund")
    owned.refresh_from_db()
    assert owned.status == "refunded" and len(provider_calls("refund")) == 1
    assert PayoutHold.objects.get().status == "released" and held(owned) == 0 == payable(owned.listing)
    row.refresh_from_db()
    assert row.status == "open"  # closing it is ADMN's


def test_mkt_t89_continue(owned: Purchase, dcc: Any) -> None:
    onboard(owned.listing.seller, dcc)
    row, admin = raised(owned), reviewer()
    settle(dcc, seller_payouts.pay_sellers)
    assert not SellerPayout.objects.exists()
    settle(dcc, marketplace.decide_purchase_dispute, row, outcome="continue", actor=admin, reason=DECISION)
    settle(dcc, seller_payouts.pay_sellers)
    assert SellerPayout.objects.get().amount_minor == 4410
    with pytest.raises(DomainError) as caught:
        marketplace.decide_purchase_dispute(row, outcome="refund", actor=admin, reason=DECISION)
    assert (caught.value.code, caught.value.details) == ("already_decided", {"outcome": "continue"})


def emitted(event: str) -> int:
    return OutboxEvent.objects.filter(type=event).count()


def test_mkt_t90_refund_waits_for_the_provider(owned: Purchase, dcc: Any) -> None:
    row, admin = raised(owned), reviewer()

    def decide() -> Any:
        return marketplace.decide_purchase_dispute(row, outcome="refund", actor=admin, reason=DECISION)

    fake_payments.fail_next("refund", times=2)
    with dcc(execute=True), pytest.raises(OutcomePending):
        decide()
    assert emitted("dispute.outcome_failed") == 1 and emitted("dispute.outcome_applied") == 0
    with pytest.raises(OutcomePending):
        decide()
    assert PurchaseDecision.objects.get().status == "pending" and PayoutHold.objects.get().status == "active"
    settle(dcc, retries.confirm, MoneyRetryRequest.objects.get(), actor=admin, reason="The provider is back.")
    assert PurchaseDecision.objects.get().status == "applied" and PayoutHold.objects.get().status == "released"
    assert emitted("dispute.outcome_applied") == 1 and decide().status == "applied"


def test_mkt_t90_automatic_retry(owned: Purchase, dcc: Any) -> None:
    row = raised(owned)
    fake_payments.fail_next("refund")
    with dcc(execute=True), pytest.raises(OutcomePending):
        marketplace.decide_purchase_dispute(row, outcome="refund", actor=reviewer(), reason=DECISION)
    assert emitted("dispute.outcome_applied") == 1 and not MoneyRetryRequest.objects.exists()


def test_mkt_t92_unsupported(owned: Purchase) -> None:
    row = raised(owned)
    for outcome, reason, code in (
        ("terminate", DECISION, "outcome_not_supported"),
        ("refund", "short", "validation_error"),
    ):
        with pytest.raises(DomainError) as caught:
            marketplace.decide_purchase_dispute(row, outcome=outcome, actor=reviewer(), reason=reason)
        assert caught.value.code == code
    assert not PurchaseDecision.objects.exists()


def test_old_dispute_allows_a_new_one_after_it_closed(owned: Purchase) -> None:
    row = raised(owned)
    Dispute.objects.filter(pk=row.pk).update(status="resolved")
    with time_machine.travel(timezone.now() + timedelta(hours=1), tick=True):
        assert dispute(owned).status_code == 201
