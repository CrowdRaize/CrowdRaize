"""MKT-F08 reviews and their moderation (MKT-F13): MKT-T61 to T66 and T91 of docs/17-mkt/tests/README.md."""

import threading
import uuid
from decimal import Decimal
from typing import Any

import pytest
from django.db import connection

from crowdraise import marketplace
from crowdraise.accounts.models import User
from crowdraise.audit.models import AuditLog
from crowdraise.marketplace import reviews
from crowdraise.marketplace.models import AgentListing, AgentRun, Purchase, Review
from crowdraise.marketplace.tests.support import (
    PURCHASES,
    SHOP,
    bought,
    client_for,
    error,
    make_buyer,
    make_user,
    on_sale,
    portable_on_sale,
    reviewer,
    set_status,
)
from crowdraise.marketplace.tests.test_purchases import told
from crowdraise.platform.errors import DomainError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
REVIEWS = "/api/v1/marketplace/reviews"


def used(purchase: Purchase) -> Purchase:
    Purchase.objects.filter(pk=purchase.pk).update(status="delivered")
    purchase.refresh_from_db()
    return purchase


def post(purchase: Purchase, user: User | None = None, **body: Any) -> Any:
    data = {"purchase_id": str(purchase.pk), "rating": 4, "text": "Good.", **body}
    return client_for(user or purchase.buyer).post(f"{SHOP}/{purchase.listing_id}/reviews", data, format="json")


@pytest.fixture
def owned(dcc: Any) -> Purchase:
    return used(bought(make_buyer(), on_sale(), dcc))


def rating(listing_id: Any) -> tuple[Decimal | None, int]:
    row = AgentListing.objects.get(pk=listing_id)
    return row.rating_avg, row.rating_count


def test_mkt_t61_review_after_use(dcc: Any) -> None:
    buyer, listing = make_buyer(), portable_on_sale()
    purchase = bought(buyer, listing, dcc)
    error(post(purchase), 403, "review_not_allowed")
    assert client_for(buyer).get(f"{PURCHASES}/{purchase.pk}/download").status_code == 200
    buyer.full_name = "Dana Reed"
    buyer.save(update_fields=["full_name"])
    response = post(purchase)
    assert response.status_code == 201, response.content
    page = client_for(make_user()).get(f"{SHOP}/{listing.pk}/reviews").json()
    assert page["next_cursor"] is None
    (row,) = page["results"]
    assert (row["rating"], row["text"], row["author"], row["edited_at"]) == (4, "Good.", "Dana Reed", None)
    detail = client_for(make_user()).get(f"{SHOP}/{listing.pk}").json()
    assert detail["reviews"] == page and rating(listing.pk) == (Decimal("4.00"), 1)
    mine = client_for(buyer).get(PURCHASES).json()["results"][0]
    assert mine["review_id"] == row["id"]


def test_mkt_t62_not_allowed(owned: Purchase, dcc: Any) -> None:
    error(post(owned, make_buyer()), 403, "review_not_allowed")
    unused = bought(make_buyer(), owned.listing, dcc)
    AgentRun.objects.create(purchase=unused, listing_version=unused.listing_version, inputs={}, status="failed")
    error(post(unused), 403, "review_not_allowed")
    Purchase.objects.filter(pk=owned.pk).update(status="refunded")
    error(post(owned), 403, "review_not_allowed")
    body = {"purchase_id": str(owned.pk), "rating": 4}
    error(client_for(owned.buyer).post(f"{SHOP}/nope/reviews", body, format="json"), 404, "not_found")


def test_mkt_t63_one_per_purchase(owned: Purchase) -> None:
    first = post(owned).json()["id"]
    assert error(post(owned), 409, "already_reviewed")["review_id"] == first
    assert Review.objects.count() == 1


def test_mkt_t64_edit(owned: Purchase, dcc: Any) -> None:
    first = post(owned, rating=5).json()["id"]
    post(used(bought(make_buyer(), owned.listing, dcc)), rating=4)
    post(used(bought(make_buyer(), owned.listing, dcc)), rating=4)
    assert rating(owned.listing_id) == (Decimal("4.33"), 3)
    client = client_for(owned.buyer)
    body = client.patch(f"{REVIEWS}/{first}", {"rating": 2}, format="json").json()
    assert (body["rating"], body["text"]) == (2, "Good.") and body["edited_at"]
    assert rating(owned.listing_id) == (Decimal("3.33"), 3)
    same = client.patch(f"{REVIEWS}/{first}", {"rating": 2}, format="json").json()
    assert same["edited_at"] == body["edited_at"]
    for pk in (first, uuid.uuid4(), "nope"):
        error(client_for(make_user()).patch(f"{REVIEWS}/{pk}", {"rating": 1}, format="json"), 404, "not_found")


@pytest.mark.parametrize("value", [0, 6, 4.5, 4.0, "4", True, None])
def test_mkt_t65_bad_rating(owned: Purchase, value: Any) -> None:
    assert list(error(post(owned, rating=value), 400, "validation_error")["fields"]) == ["rating"]


def test_mkt_t65_text(owned: Purchase) -> None:
    error(post(owned, text="a" * 2001), 400, "validation_error")
    error(post(owned, stars=5), 400, "validation_error")
    html = '<b onclick="x()">Nice</b>'
    assert post(owned, text=html).json()["text"] == html


@pytest.mark.django_db(transaction=True)
def test_mkt_t66_concurrent_reviews(dcc: Any) -> None:
    listing = on_sale()
    rows = [used(bought(make_buyer(), listing, dcc)) for _ in range(20)]
    failures: list[Any] = []

    def run(purchase: Purchase, stars: int) -> None:
        try:
            reviews.create(purchase.buyer, listing.pk, purchase_id=purchase.pk, rating=stars)
        except Exception as exc:
            failures.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(row, i % 5 + 1)) for i, row in enumerate(rows)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures and rating(listing.pk) == (Decimal("3.00"), 20)


def test_mkt_t91_hide_and_restore(owned: Purchase, dcc: Any) -> None:
    pk = post(owned, rating=1).json()["id"]
    post(used(bought(make_buyer(), owned.listing, dcc)), rating=5)
    review, admin = Review.objects.get(pk=pk), reviewer()
    for _ in range(2):
        marketplace.hide_review(review, actor=admin, reason="Insults the seller.")
    assert rating(owned.listing_id) == (Decimal("5.00"), 1) and told("moderation.decided") == {str(owned.buyer_id)}
    assert AuditLog.objects.filter(action="marketplace.review_hidden").count() == 1
    listed = client_for(make_user()).get(f"{SHOP}/{owned.listing_id}/reviews").json()["results"]
    assert pk not in {row["id"] for row in listed}
    edit = client_for(owned.buyer).patch(f"{REVIEWS}/{pk}", {"rating": 2}, format="json")
    error(edit, 409, "review_hidden")
    marketplace.restore_review(review, actor=admin, reason="The appeal was right.")
    assert rating(owned.listing_id) == (Decimal("3.00"), 2)
    review.refresh_from_db()
    assert review.hidden_at is None and review.hidden_reason == ""


def test_mkt_t92_hide_needs_a_reason(owned: Purchase) -> None:
    review = Review.objects.get(pk=post(owned).json()["id"])
    for reason in ("", "short", "a" * 501):
        with pytest.raises(DomainError) as caught:
            marketplace.hide_review(review, actor=reviewer(), reason=reason)
        assert caught.value.code == "validation_error"


def test_review_for_report(owned: Purchase) -> None:
    review, anyone = Review.objects.get(pk=post(owned).json()["id"]), make_user()
    assert marketplace.review_for_report(anyone, review.pk) == review
    set_status(owned.listing, "unpublished")
    for user, seen in ((anyone, False), (owned.buyer, True), (reviewer(), True), (reviewer("disputes"), False)):
        if seen:
            assert marketplace.review_for_report(user, review.pk) == review
        else:
            with pytest.raises(DomainError):
                marketplace.review_for_report(user, review.pk)
