"""MKT-F03 browse, search and detail: MKT-T15 to T20 of docs/17-mkt/tests/README.md."""

import json
from datetime import timedelta
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crowdraise.accounts.models import Role, User
from crowdraise.marketplace.models import AgentListing
from crowdraise.marketplace.tests.support import (
    PROMPT,
    SHOP,
    URL,
    client_for,
    document,
    error,
    hosted_body,
    make_buyer,
    make_user,
    on_sale,
    portable_on_sale,
    publish,
    set_status,
)
from crowdraise.onboarding.models import EngineerProfile

pytestmark = pytest.mark.django_db


@pytest.fixture
def api() -> Any:
    return client_for(make_buyer())


def ids(api: Any, query: str = "") -> list[str]:
    response = api.get(f"{SHOP}?{query}")
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()["results"]]


def pages(api: Any, query: str) -> list[str]:
    found: list[str] = []
    cursor = ""
    for _ in range(20):
        body = api.get(f"{SHOP}?{query}&limit=2{cursor}").json()
        found += [row["id"] for row in body["results"]]
        if body["next_cursor"] is None:
            return found
        cursor = f"&cursor={body['next_cursor']}"
    raise AssertionError("too many pages")


def test_mkt_t15_filters(api: Any) -> None:
    support = on_sale(title="Ticket helper", category="customer_support", price_minor=0, description="Answers tickets")
    posts = on_sale(title="Launch post writer", price_minor=4900)
    tool = portable_on_sale(title="Cold outreach kit", category="outreach", price_minor=9900)
    AgentListing.objects.filter(pk=posts.pk).update(rating_avg="4.50", rating_count=2)
    everything = {str(support.pk), str(posts.pk), str(tool.pk)}
    assert set(ids(api)) == everything
    for query, expected in {
        "category=outreach": tool,
        "delivery=portable": tool,
        "price_max=0": support,
        "price_min=1&price_max=5000": posts,
        "min_rating=4.5": posts,
        "q=outreach": tool,
        "q=tickets": support,
        "q=post&category=social_media&delivery=hosted&price_min=4900&price_max=4900": posts,
    }.items():
        assert ids(api, query) == [str(expected.pk)], query
    assert ids(api, "q=tickets&category=outreach") == []
    assert ids(api, "q=%22%27%20%26%20%7C%20!") == []  # operators are text, not syntax


def test_mkt_t15_a_title_match_ranks_above_a_description_match(api: Any) -> None:
    weak = on_sale(title="Support helper", description="It can also write a newsletter.")
    strong = on_sale(title="Newsletter writer", description="Writes.")
    assert ids(api, "q=newsletter") == [str(strong.pk), str(weak.pk)]
    assert pages(api, "q=writer OR helper") and len(set(pages(api, "q=newsletter"))) == 2


def test_mkt_t16_sorts_are_stable_over_pages(api: Any) -> None:
    now = timezone.now()
    rows = [on_sale() for _ in range(6)]
    for i, row in enumerate(rows):  # every key has ties
        AgentListing.objects.filter(pk=row.pk).update(
            rating_avg="4.00" if i < 4 else "4.50",
            rating_count=i % 2,
            run_count=i // 3,
            live_price_minor=1000 * (i // 2),
            first_published_at=now - timedelta(days=i // 2),
        )
    data = list(AgentListing.objects.all())
    orders: dict[str, Any] = {
        "rating": lambda x: (-x.rating_avg, -x.rating_count, -x.pk.int),
        "price_asc": lambda x: (x.live_price_minor, x.pk.int),
        "price_desc": lambda x: (-x.live_price_minor, -x.pk.int),
        "newest": lambda x: (-x.first_published_at.timestamp(), -x.pk.int),
        "popular": lambda x: (-x.run_count, -x.pk.int),
    }
    for sort, key in orders.items():
        assert pages(api, f"sort={sort}") == [str(x.pk) for x in sorted(data, key=key)], sort
    assert len(set(pages(api, "q=launch"))) == 6


def test_mkt_t17_only_what_is_on_sale(api: Any) -> None:
    seller = make_user()
    visible = on_sale()
    draft = client_for(seller).post(URL, hosted_body(), format="json").json()["id"]
    suspended, unpublished = on_sale(), on_sale()
    set_status(suspended, "suspended")
    client_for(unpublished.seller).post(f"{URL}/{unpublished.pk}/unpublish")
    gone = on_sale()
    User.objects.filter(pk=gone.seller_id).update(status="suspended")
    assert ids(api) == [str(visible.pk)]
    for pk in (draft, suspended.pk, unpublished.pk, gone.pk, "nonsense"):
        error(api.get(f"{SHOP}/{pk}"), 404, "not_found")


def test_mkt_t17_a_pending_edit_shows_the_old_version(api: Any) -> None:
    listing = on_sale()
    seller = client_for(listing.seller)
    version = seller.get(f"{URL}/{listing.pk}").json()["version"]
    changes = {"title": "Something new", "price_minor": 9900, "category": "outreach", "version": version}
    assert seller.patch(f"{URL}/{listing.pk}", changes, format="json").status_code == 200
    assert seller.post(f"{URL}/{listing.pk}/submit").status_code == 200
    body = api.get(f"{SHOP}/{listing.pk}").json()
    assert (body["title"], body["price_minor"], body["category"]) == ("Launch post writer", 4900, "social_media")
    assert ids(api, "q=something") == [] and ids(api, "category=outreach") == [] and ids(api, "price_min=5000") == []
    AgentListing.objects.filter(pk=listing.pk).update(status="rejected")
    first = AgentListing.objects.get(pk=listing.pk).first_published_at
    publish(listing.pk)
    assert ids(api, "q=something&category=outreach&price_min=5000") == [str(listing.pk)]
    assert AgentListing.objects.get(pk=listing.pk).first_published_at == first


def test_mkt_t18_detail(api: Any) -> None:
    seller = make_user()
    seller.full_name = "Sam Seller"
    seller.save(update_fields=["full_name"])
    EngineerProfile.objects.create(user=seller, headline="Builds agents")
    image = document(seller, kind="other", mime="image/png")
    listing = on_sale(seller, sample_results=[{"text": "A post"}, {"image_document": str(image.pk)}])
    body = api.get(f"{SHOP}/{listing.pk}").json()
    assert body["inputs_schema"]["required"] == ["topic"] and body["outputs_schema"]["required"] == ["post"]
    assert body["samples"][0] == {"text": "A post", "image_url": None}
    assert body["samples"][1]["image_url"].startswith("http")
    assert body["seller"] == {
        "id": str(seller.pk),
        "name": "Sam Seller",
        "headline": "Builds agents",
        "listing_count": 1,
    }
    assert body["reviews"] == {"results": [], "next_cursor": None}
    assert body["viewer"] == {"owns": False, "purchase_id": None, "can_buy": True, "reason": None}
    text = json.dumps(body)
    for secret in (PROMPT, "system_prompt", "max_tokens", "web_search", "package", "sha256"):
        assert secret not in text, secret
    mine = client_for(seller).get(f"{SHOP}/{listing.pk}").json()["viewer"]
    assert (mine["can_buy"], mine["reason"]) == (False, "own_listing")
    abroad = client_for(make_user(Role.INVESTOR)).get(f"{SHOP}/{listing.pk}").json()["viewer"]
    assert (abroad["can_buy"], abroad["reason"]) == (False, "country_required")


def test_mkt_t19_display_while_nothing_is_charged(api: Any, charging: Any) -> None:
    listing = on_sale()
    for on, display in ((True, None), (False, "free during the pilot")):
        charging(on)
        for row in (api.get(SHOP).json()["results"][0], api.get(f"{SHOP}/{listing.pk}").json()):
            assert (row["display"], row["price_minor"], row["per_run_fee_minor"]) == (display, 4900, 100)


@pytest.mark.parametrize(
    ("query", "field"),
    [
        (f"q={'x' * 101}", "q"),
        ("category=cooking", "category"),
        ("delivery=post", "delivery"),
        ("sort=random", "sort"),
        ("price_min=5&price_max=4", "price_min"),
        ("price_min=-1", "price_min"),
        ("price_max=ten", "price_max"),
        ("min_rating=6", "min_rating"),
        ("min_rating=nan", "min_rating"),
        ("limit=101", "limit"),
    ],
)
def test_mkt_t20_bad_queries(api: Any, query: str, field: str) -> None:
    assert list(error(api.get(f"{SHOP}?{query}"), 400, "validation_error")["fields"]) == [field]


def test_mkt_t20_cursor_belongs_to_its_query(api: Any) -> None:
    for _ in range(3):
        on_sale()
    cursor = api.get(f"{SHOP}?sort=newest&limit=1").json()["next_cursor"]
    for query in (f"sort=popular&cursor={cursor}", f"sort=newest&category=outreach&cursor={cursor}", "cursor=zzz"):
        error(api.get(f"{SHOP}?{query}"), 400, "invalid_cursor")


def test_mkt_t20_constant_queries(api: Any) -> None:
    on_sale()
    ids(api)  # fills the settings cache
    with CaptureQueriesContext(connection) as one:
        assert len(ids(api)) == 1
    for _ in range(5):
        on_sale()
    with CaptureQueriesContext(connection) as many:
        assert len(ids(api)) == 6
    assert len(many) == len(one)


def test_mkt_f03_signed_in_users_only() -> None:
    listing = on_sale()
    for path in (SHOP, f"{SHOP}/{listing.pk}"):
        error(client_for(None).get(path), 401, "unauthenticated")
