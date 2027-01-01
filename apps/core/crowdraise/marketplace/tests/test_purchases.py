"""MKT-F04 purchases and MKT-F05 downloads: MKT-T21 to T36 of docs/17-mkt/tests/README.md."""

import threading
import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.utils import timezone
from hypothesis import given
from hypothesis import strategies as st

from crowdraise import ledger
from crowdraise.accounts.models import Role, User
from crowdraise.audit.models import AuditLog
from crowdraise.events.models import OutboxEvent
from crowdraise.events.testing import drain
from crowdraise.funding.models import UnmatchedPayment
from crowdraise.marketplace import access, buying
from crowdraise.marketplace.models import AgentListing, Purchase
from crowdraise.marketplace.tests.support import (
    PURCHASES,
    URL,
    bought,
    buy,
    client_for,
    document,
    error,
    make_buyer,
    make_user,
    on_sale,
    portable_on_sale,
    publish,
    set_status,
)
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError
from crowdraise.startups.models import Startup

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


@pytest.fixture
def buyer() -> User:
    return make_buyer()


def balance(kind: str, owner: Any = ("platform", None)) -> int:
    return int(ledger.balance(ledger.account(kind, owner, "USD")))


def payable(listing: AgentListing) -> int:
    return balance("marketplace_payable", ("user", listing.seller_id))


def startup_of(owner: User) -> Startup:
    return Startup.objects.create(
        owner=owner, name="Acme", slug=uuid.uuid4().hex, industry="saas", stage="idea", currency="USD"
    )


def told(event_type: str) -> set[str]:
    rows = OutboxEvent.objects.filter(type="notification.requested", payload__event_type=event_type)
    return {row.payload["user_id"] for row in rows}


def test_mkt_t21_buy_and_pay(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    body = buy(buyer, listing).json()
    assert body["status"] == "pending" and body["checkout_url"].startswith("http")
    purchase = Purchase.objects.get(pk=body["purchase_id"])
    with pytest.raises(DomainError):
        access.require(buyer, purchase.pk)
    with dcc(execute=True):
        fake_payments.simulate_success(purchase.payment_request_ref)
    purchase.refresh_from_db()
    assert (purchase.status, purchase.charged, purchase.amount_minor) == ("paid", True, 4900)
    assert purchase.paid_at and purchase.refundable_until == purchase.paid_at + timedelta(days=14)
    cost = purchase.processing_cost_minor
    assert cost > 0
    assert (payable(listing), balance("platform_fees"), balance("processing_costs")) == (4410, 490 - cost, cost)
    assert balance("provider_clearing") == -4900
    event = OutboxEvent.objects.get(type="purchase.completed")
    assert event.payload == {
        "purchase_id": str(purchase.pk),
        "listing_id": str(listing.pk),
        "seller_id": str(listing.seller_id),
    }
    assert told("purchase.completed") == {str(buyer.pk), str(listing.seller_id)}
    assert AuditLog.objects.filter(action="marketplace.purchase_completed", target_id=str(purchase.pk)).count() == 1
    row = client_for(buyer).get(PURCHASES).json()["results"][0]
    assert (row["title"], row["version"], row["has_access"], row["checkout_url"]) == (
        "Launch post writer",
        1,
        True,
        None,
    )
    assert client_for(buyer).get(f"{PURCHASES.replace('purchases', 'listings')}/{listing.pk}").json()["viewer"] == {
        "owns": True,
        "purchase_id": str(purchase.pk),
        "can_buy": False,
        "reason": "already_purchased",
    }


@given(st.integers(min_value=500, max_value=1_000_000))
def test_mkt_t22_fee_split(amount: int) -> None:
    fee = buying.platform_fee(amount)
    assert fee == (amount + 5) // 10


def test_mkt_t23_replayed_webhook(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    purchase = Purchase.objects.get(pk=buy(buyer, listing).json()["purchase_id"])
    with dcc(execute=True):
        for _ in range(5):
            _replay(purchase, "evt_same")
        _replay(purchase, "evt_other")  # a new event about the same charge
    assert payable(listing) == 4410
    assert OutboxEvent.objects.filter(type="purchase.completed").count() == 1
    assert not UnmatchedPayment.objects.exists()


def _replay(purchase: Purchase, event_id: str, **changes: Any) -> None:
    from datetime import UTC, datetime

    from crowdraise.payments import webhooks
    from crowdraise.payments.types import ProviderEvent

    kind = changes.pop("type", "payment_request.succeeded")
    data = {
        "payment_request_id": purchase.payment_request_ref,
        "amount_minor": purchase.amount_minor,
        "currency": "USD",
        "charge_id": f"ch_{purchase.pk.hex[:12]}",
        "metadata": {"kind": "marketplace_purchase", "purchase_id": str(purchase.pk)},
        **changes,
    }
    webhooks.process(ProviderEvent(event_id, kind, datetime.now(UTC), data), b"{}")


def test_mkt_t24_money_that_does_not_fit_is_parked(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    purchase = Purchase.objects.get(pk=buy(buyer, listing).json()["purchase_id"])
    unknown = {"kind": "marketplace_purchase", "purchase_id": str(uuid.uuid4())}
    for reason, changes in (
        ("amount_mismatch", {"amount_minor": 4899}),
        ("currency_mismatch", {"currency": "EUR"}),
        ("superseded_request", {"payment_request_id": "pr_old"}),
        ("unknown_reference", {"metadata": unknown}),
    ):
        with dcc(execute=True):
            _replay(purchase, f"evt_{reason}", **changes)
        drain()
        assert UnmatchedPayment.objects.filter(reason=reason).count() == 1, reason
    Purchase.objects.filter(pk=purchase.pk).update(status="expired")
    with dcc(execute=True):
        _replay(purchase, "evt_late")
    drain()
    assert UnmatchedPayment.objects.filter(reason="already_paid").count() == 1
    purchase.refresh_from_db()
    assert purchase.status == "expired" and payable(listing) == 0


def test_mkt_t25_free_purchases(buyer: User, charging: Any) -> None:
    charging(False)
    pilot = buy(buyer, on_sale()).json()
    charging(True)
    free = buy(buyer, on_sale(price_minor=0)).json()
    for body in (pilot, free):
        assert (body["status"], body["checkout_url"]) == ("paid", None)
        purchase = Purchase.objects.get(pk=body["purchase_id"])
        assert (purchase.amount_minor, purchase.fee_minor, purchase.charged) == (0, 0, False)
    assert balance("platform_fees") == 0 and not PaymentEvent.objects.exists()


def test_mkt_t26_who_can_buy_what(buyer: User, dcc: Any) -> None:
    listing = on_sale()
    seller = listing.seller
    error(buy(seller, listing), 409, "own_listing")
    purchase = bought(buyer, listing, dcc)
    assert error(buy(buyer, listing), 409, "already_purchased") == {"purchase_id": str(purchase.pk)}
    error(buy(buyer, listing, startup_id=str(startup_of(make_buyer()).pk)), 404, "not_found")
    mine = startup_of(buyer)
    second = bought(buyer, listing, dcc, startup_id=str(mine.pk))
    rows = client_for(buyer).get(f"{PURCHASES}?startup_id={mine.pk}").json()["results"]
    assert [row["id"] for row in rows] == [str(second.pk)]
    error(client_for(buyer).get(f"{PURCHASES}?startup_id=x"), 400, "validation_error")
    set_status(listing, "suspended")
    error(buy(make_buyer(), listing), 404, "not_found")
    for user in (seller, make_buyer()):
        assert client_for(user).get(PURCHASES).json()["results"] == []
        with pytest.raises(DomainError):
            access.require(user, purchase.pk)


def test_mkt_t27_a_failed_payment_can_be_tried_again(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    first = buy(buyer, listing).json()
    assert buy(buyer, listing).json() == first  # an open link is reused, so there is one thing to pay
    purchase = Purchase.objects.get(pk=first["purchase_id"])
    with dcc(execute=True):
        fake_payments.simulate_failure(purchase.payment_request_ref)
    assert told("payment.failed") == {str(buyer.pk)}
    again = buy(buyer, listing).json()
    assert again["purchase_id"] == first["purchase_id"] and again["checkout_url"] != first["checkout_url"]
    purchase.refresh_from_db()
    assert (purchase.attempt, purchase.status) == (2, "pending")
    with dcc(execute=True):
        fake_payments.simulate_success(purchase.payment_request_ref)
    purchase.refresh_from_db()
    assert purchase.status == "paid" and payable(listing) == 4410


def test_mkt_t27_the_processor_is_down(buyer: User, charging: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from crowdraise.payments.fake import FakePaymentProvider
    from crowdraise.platform.providers.errors import ProviderError

    listing = on_sale()

    def down(*_: Any, **__: Any) -> None:
        raise ProviderError("down")

    with monkeypatch.context() as patch:
        patch.setattr(FakePaymentProvider, "create_payment_request", down)
        error(buy(buyer, listing, key="same"), 503, "provider_unavailable")
    assert buy(buyer, listing, key="same").json()["checkout_url"]
    assert Purchase.objects.count() == 1


def test_mkt_t27_a_bank_debit_on_its_way_is_not_asked_for_again(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    first = buy(buyer, listing, method="ach_debit").json()
    purchase = Purchase.objects.get(pk=first["purchase_id"])
    with dcc(execute=True):
        fake_payments.simulate_processing(purchase.payment_request_ref)
    assert buy(buyer, listing, method="card").json() == first
    Purchase.objects.update(checkout_at=timezone.now() - timedelta(days=8))
    assert buying.expire_pending() == 0
    with dcc(execute=True):
        fake_payments.simulate_success(purchase.payment_request_ref)
    purchase.refresh_from_db()
    assert purchase.status == "paid"


def test_mkt_t28_price_is_fixed_at_checkout(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    purchase = Purchase.objects.get(pk=buy(buyer, listing).json()["purchase_id"])
    _new_version(listing, price_minor=9900)
    with dcc(execute=True):
        fake_payments.simulate_success(purchase.payment_request_ref)
    purchase.refresh_from_db()
    assert (purchase.status, purchase.amount_minor, purchase.listing_version.version) == ("paid", 4900, 1)
    row = client_for(buyer).get(PURCHASES).json()["results"][0]
    assert (row["version"], row["latest_version"]) == (1, 2)


def _new_version(listing: AgentListing, **changes: Any) -> None:
    seller = client_for(listing.seller)
    version = seller.get(f"{URL}/{listing.pk}").json()["version"]
    response = seller.patch(f"{URL}/{listing.pk}", {"version": version, **changes}, format="json")
    assert response.status_code == 200, response.content
    publish(listing.pk)


def test_mkt_t28_a_new_checkout_takes_the_new_price(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    purchase = Purchase.objects.get(pk=buy(buyer, listing).json()["purchase_id"])
    old = purchase.payment_request_ref
    _new_version(listing, price_minor=9900)
    buy(buyer, listing)
    purchase.refresh_from_db()
    assert (purchase.amount_minor, purchase.fee_minor, purchase.listing_version.version) == (9900, 990, 2)
    with dcc(execute=True):
        fake_payments.simulate_success(old)
    drain()
    assert UnmatchedPayment.objects.get().reason == "superseded_request"


def test_mkt_t29_expiry(buyer: User, charging: Any) -> None:
    listing = on_sale()
    first = buy(buyer, listing).json()["purchase_id"]
    assert buying.expire_pending() == 0
    Purchase.objects.update(checkout_at=timezone.now() - timedelta(days=7, minutes=1))
    assert (buying.expire_pending(), buying.expire_pending()) == (1, 0)
    assert client_for(buyer).get(PURCHASES).json()["results"] == []
    assert buy(buyer, listing).json()["purchase_id"] != first


def test_mkt_t30_returned_payment(buyer: User, charging: Any, dcc: Any) -> None:
    listing = on_sale()
    purchase = bought(buyer, listing, dcc, method="ach_debit")
    with dcc(execute=True):
        fake_payments.simulate_ach_return(purchase.payment_request_ref)
    purchase.refresh_from_db()
    assert purchase.status == "refunded" and purchase.access_revoked_at
    for kind in ("platform_fees", "processing_costs", "provider_clearing"):
        assert balance(kind) == 0
    assert payable(listing) == 0 and told("payment.returned") == {str(buyer.pk)}
    error(client_for(buyer).get(f"{PURCHASES}/{purchase.pk}/download"), 404, "not_found")
    assert bought(buyer, listing, dcc).pk != purchase.pk


def test_mkt_t31_country_and_status(charging: Any) -> None:
    listing = on_sale()
    error(buy(make_user(Role.FOUNDER), listing), 403, "country_required")
    abroad = make_buyer()
    User.objects.filter(pk=abroad.pk).update(country="FR")
    abroad.refresh_from_db()
    error(buy(abroad, listing), 403, "country_not_supported")
    assert buy(make_user(Role.FOUNDER, status="suspended"), listing).status_code == 403
    error(buy(make_buyer(), listing, startup_id="x"), 400, "validation_error")
    response = client_for(make_buyer()).post(f"/api/v1/marketplace/listings/{listing.pk}/buy", {}, format="json")
    error(response, 400, "idempotency_key_required")


def test_mkt_t32_a_pilot_purchase_keeps_its_access(buyer: User, charging: Any, dcc: Any) -> None:
    charging(False)
    purchase = bought(buyer, on_sale(), dcc)
    charging(True)
    assert access.require(buyer, purchase.pk).charged is False


# --- MKT-F05 ------------------------------------------------------------------------------------------------------


def test_mkt_t33_download(buyer: User, dcc: Any) -> None:
    listing = portable_on_sale()
    purchase = bought(buyer, listing, dcc)
    url = f"{PURCHASES}/{purchase.pk}/download"
    response = client_for(buyer).get(url)
    body = response.json()
    assert body["url"].startswith("http") and "X-Amz-Expires=300" in body["url"]
    assert (body["filename"], body["sha256"], body["version"]) == ("agent.zip", "ab" * 32, 1)
    assert response["Cache-Control"] == "no-store"
    purchase.refresh_from_db()
    first = purchase.first_downloaded_at
    assert (purchase.status, purchase.download_count) == ("delivered", 1) and first
    for _ in range(3):
        assert client_for(buyer).get(url).status_code == 200
    purchase.refresh_from_db()
    assert (purchase.first_downloaded_at, purchase.download_count) == (first, 4)
    assert AuditLog.objects.filter(action="marketplace.purchase_downloaded").count() == 1


def test_mkt_t34_only_the_buyer_downloads(buyer: User, charging: Any, dcc: Any) -> None:
    listing = portable_on_sale()
    pending = buy(buyer, listing).json()["purchase_id"]
    error(client_for(buyer).get(f"{PURCHASES}/{pending}/download"), 404, "not_found")
    charging(False)
    other = make_buyer()
    purchase = bought(other, listing, dcc)
    for user in (buyer, listing.seller):
        error(client_for(user).get(f"{PURCHASES}/{purchase.pk}/download"), 404, "not_found")
    Purchase.objects.filter(pk=purchase.pk).update(access_revoked_at=timezone.now())
    for pk in (purchase.pk, "x"):
        error(client_for(other).get(f"{PURCHASES}/{pk}/download"), 404, "not_found")


def test_mkt_t34_the_general_file_route_stays_closed(buyer: User, dcc: Any) -> None:
    from crowdraise.files import services as files

    listing = portable_on_sale()
    bought(buyer, listing, dcc)
    assert listing.published_version and listing.published_version.package_document_id
    with pytest.raises(DomainError):  # it would hand out the file without counting it as delivered
        files.get_for_user(listing.published_version.package_document_id, buyer)


def test_mkt_t35_nothing_to_download(buyer: User, dcc: Any) -> None:
    hosted = bought(buyer, on_sale(), dcc)
    error(client_for(buyer).get(f"{PURCHASES}/{hosted.pk}/download"), 409, "not_portable")
    listing = portable_on_sale()
    purchase = bought(buyer, listing, dcc)
    package = listing.published_version.package_document  # type: ignore[union-attr]
    assert package is not None
    package.scan_status = "infected"
    package.save(update_fields=["scan_status"])
    from crowdraise.marketplace.tests.support import reviewer

    admin = reviewer()
    for _ in range(2):
        error(client_for(buyer).get(f"{PURCHASES}/{purchase.pk}/download"), 409, "file_not_available")
    purchase.refresh_from_db()
    assert (purchase.status, purchase.download_count) == ("paid", 0)
    assert str(admin.pk) in told("marketplace.package_unavailable")
    assert str(buyer.pk) not in told("marketplace.package_unavailable")


def test_mkt_t35_a_suspended_listing_stays_available_to_its_buyers(buyer: User, dcc: Any) -> None:
    listing = portable_on_sale()
    purchase = bought(buyer, listing, dcc)
    set_status(listing, "suspended")
    assert client_for(buyer).get(f"{PURCHASES}/{purchase.pk}/download").status_code == 200


def test_mkt_t36_versions(buyer: User, dcc: Any) -> None:
    listing = portable_on_sale()
    purchase = bought(buyer, listing, dcc)
    url = f"{PURCHASES}/{purchase.pk}/download"
    assert client_for(buyer).get(f"{url}?version=latest").json()["version"] == 1
    newer = document(listing.seller)
    _new_version(listing, package_document=str(newer.pk))
    assert client_for(buyer).get(url).json()["version"] == 1
    latest = client_for(buyer).get(f"{url}?version=latest").json()
    assert latest["version"] == 2 and str(newer.pk) in latest["url"]
    set_status(listing, "suspended")
    assert client_for(buyer).get(f"{url}?version=latest").json()["version"] == 1
    error(client_for(buyer).get(f"{url}?version=3"), 400, "validation_error")


def test_mkt_f04_openapi(buyer: User) -> None:
    schema = client_for(buyer).get("/api/v1/schema?format=json").json()
    found = {op["operationId"] for methods in schema["paths"].values() for op in methods.values()}
    assert {
        "marketplace_listings",
        "marketplace_listing_detail",
        "marketplace_buy",
        "marketplace_purchases",
        "marketplace_purchase_download",
    } <= found


@pytest.mark.django_db(transaction=True)
def test_mkt_f04_two_checkouts_at_once_make_one_purchase() -> None:
    listing, user = on_sale(), make_buyer()
    barrier, results = threading.Barrier(2), []

    def run() -> None:
        try:
            barrier.wait()
            results.append(buying.buy(user, listing.pk).status)
        except DomainError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(results) == ["already_purchased", "paid"] and Purchase.objects.count() == 1
