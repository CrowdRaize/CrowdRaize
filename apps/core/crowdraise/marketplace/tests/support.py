"""Helpers shared by the MKT tests (tests/README.md section 1); each feature adds what it needs."""

import copy
import uuid
from typing import Any

from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth.tests.factories import AdminFactory, force_mfa
from crowdraise.files.models import Document
from crowdraise.marketplace import review, services
from crowdraise.marketplace.models import AgentListing, Purchase
from crowdraise.onboarding.models import PersonalDetails
from crowdraise.payments.testing import fake_payments

URL = "/api/v1/marketplace/seller/listings"
SHOP = "/api/v1/marketplace/listings"
PURCHASES = "/api/v1/marketplace/purchases"
ADMIN_URL = "/api/v1/admin/marketplace/listings"
PROMPT = "You write short, factual launch posts for startups."
INPUTS = {"type": "object", "properties": {"topic": {"type": "string", "maxLength": 200}}, "required": ["topic"]}
OUTPUTS = {"type": "object", "properties": {"post": {"type": "string"}}, "required": ["post"]}
HOSTED = {"system_prompt": PROMPT, "tools": ["web_search"], "model": "standard", "max_tokens_per_run": 2000}


def make_user(role: str = Role.ENGINEER, status: str = UserStatus.ACTIVE) -> User:
    return User.objects.create_user(f"{uuid.uuid4().hex}@example.com", role=role, status=status)


def client_for(user: User | None) -> Any:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


def document(owner: User, kind: str = "agent_package", mime: str = "application/zip", scan: str = "clean") -> Document:
    pk = uuid.uuid4()
    return Document.objects.create(
        id=pk,
        owner=owner,
        kind=kind,
        filename="agent.zip",
        s3_key=f"documents/{kind}/{owner.pk}/{pk}",
        declared_mime=mime,
        mime=mime,
        size=1200,
        sha256="ab" * 32,
        upload_status="uploaded",
        scan_status=scan,
    )


def hosted_body(**changes: Any) -> dict[str, Any]:
    body = {
        "title": "Launch post writer",
        "category": "social_media",
        "delivery": "hosted",
        "description": "Writes three launch posts from one topic.",
        "inputs_schema": INPUTS,
        "outputs_schema": OUTPUTS,
        "sample_results": [{"text": "Today we are opening the doors."}],
        "price_minor": 4900,
        "per_run_fee_minor": 100,
        "hosted": HOSTED,
    }
    return copy.deepcopy({**body, **changes})


def portable_body(package: Document, **changes: Any) -> dict[str, Any]:
    body = hosted_body(delivery="portable", per_run_fee_minor=0, package_document=str(package.pk))
    del body["hosted"]
    return {**body, **changes}


def error(response: Any, status: int, code: str) -> dict[str, Any]:
    body = response.json()
    assert (response.status_code, body["error"]["code"]) == (status, code), body
    details: dict[str, Any] = body["error"]["details"]
    return details


def set_status(listing: AgentListing, status: str) -> None:
    AgentListing.objects.filter(pk=listing.pk).update(status=status)


def reviewer(*areas: str) -> User:
    user: User = AdminFactory(permissions=list(areas or ("marketplace",)))
    return user


def reviewer_client(user: User | None = None) -> Any:
    client = APIClient()
    force_mfa(client, user or reviewer())
    return client


def decide(client: Any, listing_id: Any, decision: str, reason: str = "", key: str = "", **extra: Any) -> Any:
    return client.post(
        f"{ADMIN_URL}/{listing_id}/decision",
        {"decision": decision, "reason": reason, **extra},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


def publish(listing_id: Any) -> AgentListing:
    """Submit and approve, through the real services."""
    listing = AgentListing.objects.select_related("seller").get(pk=listing_id)
    services.submit_listing(listing.seller, listing_id)
    return review.decide(listing, review.APPROVE, actor=reviewer())


def on_sale(seller: User | None = None, **changes: Any) -> AgentListing:
    """A hosted listing that went through create, submit and approve."""
    seller = seller or make_user()
    listing = services.create_listing(seller, _validated(hosted_body(**changes)))
    return publish(listing.pk)


def portable_on_sale(seller: User | None = None, **changes: Any) -> AgentListing:
    seller = seller or make_user()
    listing = services.create_listing(seller, _validated(portable_body(document(seller), **changes)))
    return publish(listing.pk)


def _validated(body: dict[str, Any]) -> dict[str, Any]:
    from crowdraise.marketplace.api.serializers import ListingInputSerializer

    serializer = ListingInputSerializer(data=body)
    serializer.is_valid(raise_exception=True)
    data: dict[str, Any] = serializer.validated_data
    return data


def make_buyer(role: str = Role.FOUNDER) -> User:
    """An active US user with a state, so money features are open."""
    user = make_user(role)
    user.country = "US"
    user.save(update_fields=["country"])
    PersonalDetails.objects.update_or_create(user=user, defaults={"state": "CA"})
    return user


def buy(user: User, listing: Any, key: str = "", **body: Any) -> Any:
    return client_for(user).post(
        f"{SHOP}/{getattr(listing, 'pk', listing)}/buy",
        body,
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


def bought(user: User, listing: AgentListing, dcc: Any, **body: Any) -> Purchase:
    """A purchase that is paid: through the fake processor when it costs something."""
    response = buy(user, listing, **body)
    assert response.status_code == 200, response.content
    purchase = Purchase.objects.get(pk=response.json()["purchase_id"])
    if purchase.payment_request_ref:
        with dcc(execute=True):
            assert fake_payments.simulate_success(purchase.payment_request_ref).delivered_status == 200
        purchase.refresh_from_db()
    assert purchase.status == "paid"
    return purchase


def give_credits(user: User, amount_minor: int) -> None:
    """Credits as a paid top-up would post them."""
    from crowdraise import ledger
    from crowdraise.marketplace import buying, credits

    clearing = buying.platform_account("provider_clearing", "USD")
    lines = [(clearing, -amount_minor), (credits.account(user.pk), amount_minor)]
    ledger.post("credit_topup", ("credit_top_up", uuid.uuid4()), lines, f"test:{uuid.uuid4()}")


def onboard(user: User, dcc: Any) -> None:
    """A seller (or buyer) with an active payout account."""
    from crowdraise.funding.tests.support import drain
    from crowdraise.milestones import payouts

    if user.country != "US":
        user.country = "US"
        user.save(update_fields=["country"])
        PersonalDetails.objects.update_or_create(user=user, defaults={"state": "CA"})
    with dcc(execute=True):
        payouts.start_onboarding(user)
    drain(dcc)


def settle(dcc: Any, fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Call `fn`, then run what it queued: tasks on commit and events."""
    from crowdraise.funding.tests.support import drain

    with dcc(execute=True):
        result = fn(*args, **kwargs)
    drain(dcc)
    return result


def provider_calls(method: str) -> list[dict[str, Any]]:
    from crowdraise.payments.state import FakeState

    return [call["kwargs"] for call in FakeState().items("calls") if call["method"] == method]
