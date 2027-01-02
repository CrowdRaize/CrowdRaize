"""Checks across the whole module: MKT-T93 to T96 and T98 of docs/17-mkt/tests/README.md."""

import logging
import uuid
from typing import Any

import pytest
from django.db.models import Sum
from drf_spectacular.generators import SchemaGenerator
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crowdraise.accounts.models import Role
from crowdraise.audit.models import AuditLog
from crowdraise.events.models import OutboxEvent
from crowdraise.ledger.models import Posting
from crowdraise.marketplace import refunds, seller_payouts
from crowdraise.marketplace.models import AgentRun
from crowdraise.marketplace.tests.support import (
    PROMPT,
    bought,
    client_for,
    error,
    give_credits,
    make_buyer,
    on_sale,
    onboard,
    settle,
)
from crowdraise.marketplace.tests.test_runs import answer, finished
from crowdraise.platform import providers

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
ROOT = "/api/v1/"
ID = "{id}"
# (method, path, needs a key, role that may call it or None for everybody)
ROUTES = [
    ("get", "marketplace/listings", False, None),
    ("get", f"marketplace/listings/{ID}", False, None),
    ("post", f"marketplace/listings/{ID}/buy", True, None),
    ("get", f"marketplace/listings/{ID}/reviews", False, None),
    ("post", f"marketplace/listings/{ID}/reviews", False, None),
    ("patch", f"marketplace/reviews/{ID}", False, None),
    ("get", "marketplace/purchases", False, None),
    ("get", f"marketplace/purchases/{ID}", False, None),
    ("get", f"marketplace/purchases/{ID}/download", False, None),
    ("get", f"marketplace/purchases/{ID}/runs", False, None),
    ("post", f"marketplace/purchases/{ID}/runs", True, None),
    ("post", f"marketplace/purchases/{ID}/refund", True, None),
    ("get", f"marketplace/runs/{ID}", False, None),
    ("get", "marketplace/credits", False, None),
    ("get", "marketplace/credits/history", False, None),
    ("post", "marketplace/credits/top-up", True, None),
    ("get", "marketplace/seller/earnings", False, "engineer"),
    ("get", "marketplace/seller/listings", False, "engineer"),
    ("post", "marketplace/seller/listings", False, "engineer"),
    ("get", f"marketplace/seller/listings/{ID}", False, "engineer"),
    ("patch", f"marketplace/seller/listings/{ID}", False, "engineer"),
    ("delete", f"marketplace/seller/listings/{ID}", False, "engineer"),
    ("post", f"marketplace/seller/listings/{ID}/submit", False, "engineer"),
    ("post", f"marketplace/seller/listings/{ID}/unpublish", False, "engineer"),
    ("get", "admin/marketplace/listings", False, "admin"),
    ("get", f"admin/marketplace/listings/{ID}", False, "admin"),
    ("post", f"admin/marketplace/listings/{ID}/decision", True, "admin"),
]
BODIES = {
    "reviews": {"purchase_id": str(uuid.uuid4()), "rating": 4},
    "runs": {"inputs": {}},
    "refund": {"reason": "Not needed."},
}


def call(client: Any, method: str, path: str, key: bool = True) -> Any:
    extra = {"HTTP_IDEMPOTENCY_KEY": uuid.uuid4().hex} if key else {}
    url = ROOT + path.replace(ID, str(uuid.uuid4()))
    return getattr(client, method)(url, BODIES.get(path.rsplit("/", 1)[-1], {}), format="json", **extra)


@pytest.mark.parametrize(("method", "path", "money", "role"), ROUTES)
def test_mkt_t93_t94_access(method: str, path: str, money: bool, role: str | None) -> None:
    assert call(client_for(None), method, path).status_code == 401
    founder = client_for(make_buyer(Role.FOUNDER))
    if role is not None:
        assert call(founder, method, path).status_code == 403
        return
    if ID in path:
        error(call(founder, method, path), 404, "not_found")
    if money:
        error(call(founder, method, path, key=False), 400, "idempotency_key_required")


def test_mkt_t93_the_list_is_complete() -> None:
    from crowdraise.marketplace.api import urls

    listed = {path.replace(ID, "*") for _, path, _, _ in ROUTES}
    real = set()
    for route in urls.urlpatterns:
        text = str(route.pattern)
        for name in ("listing_id", "purchase_id", "run_id", "review_id"):
            text = text.replace(f"<str:{name}>", "*")
        real.add(text)
    assert listed == real


def test_mkt_t95_nothing_private_is_logged(charging: Any, dcc: Any, caplog: Any) -> None:
    caplog.set_level(logging.DEBUG)
    seller = make_buyer(Role.ENGINEER)
    onboard(seller, dcc)
    buyer, listing = make_buyer(), on_sale(seller)
    purchase = bought(buyer, listing, dcc)
    give_credits(buyer, 1000)
    secret_in, secret_out = "secret-topic-4711", "secret-output-0815"
    providers.get("llm").script("/v1/graphs/marketplace-agent", answer({"post": secret_out}))
    from crowdraise.marketplace.tests.test_runs import start

    with dcc(execute=True):
        assert start(purchase, inputs={"topic": secret_in}).status_code == 202
    assert AgentRun.objects.get().status == "succeeded"
    settle(dcc, seller_payouts.pay_sellers)
    places = {
        "log": " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records if r.name.startswith("crowdraise")),
        "audit": str(list(AuditLog.objects.values_list("data", flat=True))),
        "outbox": str(list(OutboxEvent.objects.values_list("payload", flat=True))),
    }
    for place, text in places.items():
        for word in (secret_in, secret_out, PROMPT, purchase.checkout_url or "checkout.example", buyer.email):
            assert word not in text, (place, word)


STEP = st.sampled_from(["buy", "run", "refund", "pay"])


@settings(max_examples=8, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=st.lists(STEP, min_size=3, max_size=10), price=st.integers(1000, 9000), fee=st.integers(10, 900))
def test_mkt_t96_money_always_adds_up(steps: list[str], price: int, fee: int, charging: Any, dcc: Any) -> None:
    seller = make_buyer(Role.ENGINEER)
    onboard(seller, dcc)
    listing = on_sale(seller, price_minor=price, per_run_fee_minor=fee)
    owned: list[Any] = []
    for step in steps:
        if step == "buy":
            owned.append(bought(make_buyer(), listing, dcc))
            give_credits(owned[-1].buyer, 2000)
        elif step == "run" and owned:
            providers.get("llm").script("/v1/graphs/marketplace-agent", answer({"post": "Hello."}))
            finished(owned[-1], dcc)
        elif step == "refund" and owned:
            settle(
                dcc,
                refunds.refund_purchase,
                owned.pop(),
                cause="admin",
                actor=None,
                reason="Asked by support.",
                enforce_policy=False,
            )
        elif step == "pay":
            settle(dcc, seller_payouts.pay_sellers)
    assert (Posting.objects.aggregate(total=Sum("amount_minor"))["total"] or 0) == 0
    total = seller_payouts.earnings(seller)["totals"][0]
    due = Posting.objects.filter(account=seller_payouts.payable(seller.pk)).aggregate(total=Sum("amount_minor"))
    assert total["net_minor"] - total["paid_out_minor"] == (due["total"] or 0)
    assert total["gross_minor"] - total["refunded_minor"] - total["fees_minor"] == total["net_minor"]


def test_mkt_t98_openapi() -> None:
    paths = SchemaGenerator().get_schema(request=None, public=True)["paths"]  # type: ignore[no-untyped-call]
    found = {
        operation["operationId"]: operation
        for path, methods in paths.items()
        if "marketplace" in path
        for operation in methods.values()
    }
    assert len(found) >= len(ROUTES)
    for name, operation in found.items():
        assert name.startswith(("marketplace_", "admin_marketplace_")), name
        assert "401" in operation["responses"] or "403" in operation["responses"] or len(operation["responses"]) > 1
    refund = str(found["marketplace_purchase_refund"])
    for code in ("refund_not_allowed", "dispute_open", "idempotency_key_required", "not_found"):
        assert code in refund
