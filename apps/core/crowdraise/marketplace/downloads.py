"""Delivery of a portable agent (MKT-F05). Handing out a link counts as the download, because the transfer itself
happens at the storage and can't be seen. Documents get no general access rule for buyers for the same reason."""

from datetime import datetime
from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.funding.alerts import notify_admins
from crowdraise.marketplace import access
from crowdraise.marketplace.models import AgentListingVersion, Delivery, ListingStatus, Purchase, PurchaseStatus
from crowdraise.platform.errors import DomainError

ADMIN_AREA = "marketplace"


def _version(purchase: Purchase, latest: bool) -> AgentListingVersion:
    """The version that was bought, or a newer one on sale when asked for (MKT-A12)."""
    bought, live = purchase.listing_version, purchase.listing.published_version
    if (
        latest
        and live is not None
        and live.version > bought.version
        and live.content["delivery"] == Delivery.PORTABLE
        and purchase.listing.status != ListingStatus.SUSPENDED
    ):
        return live
    return bought


def _alert(version: AgentListingVersion) -> None:
    with transaction.atomic():
        notify_admins(
            "marketplace.package_unavailable",
            body="Buyers can't download an agent they bought: its package is missing or didn't pass the malware scan.",
            payload={"listing_id": str(version.listing_id), "version": version.version},
            area=ADMIN_AREA,
            path=f"/admin/marketplace/listings/{version.listing_id}",
            dedupe_key=f"marketplace.package_unavailable:{version.pk}",
        )


def download(user: User, purchase_id: Any, *, latest: bool = False) -> dict[str, Any]:
    with transaction.atomic():
        purchase = access.require(user, purchase_id, lock=True)  # a refund locks the same row: only one can win
        version = _version(purchase, latest)
        if version.content["delivery"] != Delivery.PORTABLE:
            raise DomainError("not_portable", "This agent runs on CrowdRaise and has no download.", 409)
        link = _link(version)
        if link is not None:
            _delivered(purchase, user)
    if link is None:
        _alert(version)
        raise DomainError("file_not_available", "This file can't be downloaded right now. We're looking into it.", 409)
    url, expires_at, document = link
    return {
        "url": url,
        "expires_at": expires_at,
        "filename": document.filename,
        "sha256": version.sha256,
        "version": version.version,
    }


def _link(version: AgentListingVersion) -> tuple[str, datetime, Document] | None:
    document = version.package_document
    if document is None:
        return None
    try:
        url, expires_at = storage.presign_download(document, document.owner)
    except DomainError:
        return None
    return url, expires_at, document


def _delivered(purchase: Purchase, user: User) -> None:
    purchase.download_count += 1
    if purchase.first_downloaded_at is None:
        purchase.first_downloaded_at, purchase.status = timezone.now(), PurchaseStatus.DELIVERED
        audit.record(
            actor=user,
            action="marketplace.purchase_downloaded",
            target_type="agent_purchase",
            target_id=purchase.pk,
            data={"version": purchase.listing_version.version},
        )
    purchase.save(update_fields=["download_count", "first_downloaded_at", "status", "updated_at"])
