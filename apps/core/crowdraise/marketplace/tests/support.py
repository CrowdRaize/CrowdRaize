"""Helpers shared by the MKT tests (tests/README.md section 1); each feature adds what it needs."""

import copy
import uuid
from typing import Any

from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.files.models import Document
from crowdraise.marketplace import services
from crowdraise.marketplace.models import AgentListing, AgentListingVersion, ListingStatus

URL = "/api/v1/marketplace/seller/listings"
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


@transaction.atomic
def publish(listing_id: Any) -> AgentListing:
    """What the approval of MKT-F02 will do. Replace this with the real decision when F02 exists."""
    listing = AgentListing.objects.get(pk=listing_id)
    package = services.package_of(listing)
    version = AgentListingVersion.objects.create(
        listing=listing,
        version=listing.versions.count() + 1,
        content=services.content_of(listing),
        package_document=package.document if package else None,
        sha256=package.sha256 if package else "",
        price_minor=listing.price_minor,
        per_run_fee_minor=listing.per_run_fee_minor,
        published_at=timezone.now(),
    )
    listing.status, listing.published_version = ListingStatus.PUBLISHED, version
    listing.save(update_fields=["status", "published_version"])
    return listing
