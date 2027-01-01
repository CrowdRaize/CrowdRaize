"""Reviews by buyers who used the agent (MKT-F08), and the moderation of them (MKT-F13)."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Avg, Count, QuerySet
from django.utils import timezone

from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.funding.alerts import admin_ids
from crowdraise.marketplace import access, browse
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import AgentListing, Purchase, PurchaseStatus, Review
from crowdraise.notifications.services import notify
from crowdraise.platform.errors import DomainError


def visible(listing: AgentListing) -> QuerySet[Review]:
    return Review.objects.filter(listing=listing, hidden_at__isnull=True).select_related("buyer")


def recompute(listing_id: UUID) -> None:
    """Rating and count from the visible rows, with the listing locked, so that concurrent reviews all count."""
    listing = AgentListing.objects.select_for_update().get(pk=listing_id)
    found = visible(listing).aggregate(average=Avg("rating"), count=Count("pk"))
    average = Decimal(str(found["average"] or 0)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    AgentListing.objects.filter(pk=listing_id).update(rating_avg=average, rating_count=found["count"])


@transaction.atomic
def create(user: User, listing_id: Any, *, purchase_id: UUID, rating: int, text: str = "") -> Review:
    try:
        listing = AgentListing.objects.filter(pk=UUID(str(listing_id))).first()
    except ValueError:
        listing = None
    if listing is None:
        raise access.not_found()
    rows = Purchase.objects.select_for_update().filter(pk=purchase_id, buyer=user, listing=listing)
    purchase = rows.first()
    if purchase is None or purchase.status != PurchaseStatus.DELIVERED or purchase.access_revoked_at is not None:
        raise DomainError("review_not_allowed", "You can review an agent after you have used it.", 403)
    existing = Review.objects.filter(purchase=purchase).first()
    if existing is not None:
        raise DomainError("already_reviewed", "You already reviewed this agent.", 409, {"review_id": str(existing.pk)})
    review = Review.objects.create(listing=listing, purchase=purchase, buyer=user, rating=rating, text=text)
    recompute(listing.pk)
    return review


def _locked(review_id: Any) -> Review | None:
    try:
        return Review.objects.select_for_update(of=("self",)).filter(pk=UUID(str(review_id))).first()
    except ValueError:
        return None


@transaction.atomic
def update(user: User, review_id: Any, **changes: Any) -> Review:
    review = _locked(review_id)
    if review is None or review.buyer_id != user.pk:
        raise access.not_found()
    if review.hidden_at is not None:
        raise DomainError("review_hidden", "This review was hidden by a moderator and can't be changed.", 409)
    changed = [name for name, value in changes.items() if getattr(review, name) != value]
    if changed:
        for name in changed:
            setattr(review, name, changes[name])
        review.edited_at = timezone.now()
        review.save(update_fields=[*changed, "edited_at", "updated_at"])
        recompute(review.listing_id)
    return review


# --- Moderation (MKT-F13): called by ADMN ---------------------------------------------------------------------------


def _reason(reason: str) -> str:
    text = (reason or "").strip()
    if not c.HIDE_REASON_MIN <= len(text) <= c.HIDE_REASON_MAX:
        message = f"{c.HIDE_REASON_MIN} to {c.HIDE_REASON_MAX} characters."
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"reason": [message]}})
    return text


def _moderate(review: Review, *, hide: bool, actor: User, reason: str) -> Review:
    text = _reason(reason)
    row = _locked(review.pk)
    assert row is not None  # noqa: S101 - reviews are never deleted
    if (row.hidden_at is not None) == hide:
        return row  # a repeated call
    row.hidden_at, row.hidden_by, row.hidden_reason = (timezone.now(), actor, text) if hide else (None, None, "")
    row.save(update_fields=["hidden_at", "hidden_by", "hidden_reason", "updated_at"])
    recompute(row.listing_id)
    audit.record(
        actor=actor,
        action="marketplace.review_hidden" if hide else "marketplace.review_restored",
        target_type="agent_review",
        target_id=row.pk,
        data={"listing_id": str(row.listing_id)},
        reason=text,
    )
    return row


@transaction.atomic
def hide(review: Review, *, actor: User, reason: str) -> Review:
    row = _moderate(review, hide=True, actor=actor, reason=reason)
    notify(
        row.buyer_id,
        "moderation.decided",
        body="A moderator has hidden your review of an agent, so it no longer counts.",
        payload={"review_id": str(row.pk), "listing_id": str(row.listing_id)},
        path=f"/marketplace/{row.listing_id}",
        dedupe_key=f"marketplace.review_hidden:{row.pk}:{row.hidden_at.isoformat() if row.hidden_at else ''}",
    )
    return row


@transaction.atomic
def restore(review: Review, *, actor: User, reason: str) -> Review:
    return _moderate(review, hide=False, actor=actor, reason=reason)


def for_report(user: User, review_id: Any) -> Review:
    """The review if this user can see it, else 404 (ADMN-F04)."""
    try:
        review = Review.objects.select_related("listing").filter(pk=UUID(str(review_id))).first()
    except ValueError:
        review = None
    if review is None:
        raise access.not_found()
    if review.buyer_id == user.pk or (user.role == Role.ADMIN and user.pk in admin_ids(c.ADMIN_AREA)):
        return review
    if review.hidden_at is not None or not browse.on_sale().filter(pk=review.listing_id).exists():
        raise access.not_found()
    return review
