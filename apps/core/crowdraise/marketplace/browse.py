"""What buyers see (MKT-F03). Everything comes from the version on sale, never from the seller's pending edit, and
never includes the system prompt, the tool settings or the package."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import BigIntegerField, F, Q, QuerySet, Value
from django.db.models.functions import Cast
from django.http import QueryDict

from crowdraise.accounts.models import User, UserStatus
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import (
    AgentListing,
    AgentListingVersion,
    Category,
    Delivery,
    ListingStatus,
    Purchase,
    PurchaseStatus,
)
from crowdraise.matching.pagination import KeysetCursor, parse_cursor_datetime, parse_cursor_int, parse_cursor_uuid
from crowdraise.onboarding import eligibility
from crowdraise.onboarding.models import EngineerProfile
from crowdraise.platform import settings_service
from crowdraise.platform.errors import DomainError
from crowdraise.startups.models import Startup

DEFAULT_LIMIT, MAX_LIMIT = 20, 100
MAX_AMOUNT = 10**15


def charging_enabled() -> bool:
    return bool(settings_service.get("CHARGING_ENABLED"))


def on_sale() -> QuerySet[AgentListing]:
    """Listings buyers may see: a version on sale, not suspended, from an active seller."""
    return (
        AgentListing.objects.filter(published_version__isnull=False, seller__status=UserStatus.ACTIVE)
        .exclude(status__in=(ListingStatus.SUSPENDED, ListingStatus.UNPUBLISHED))
        .select_related("published_version", "seller")
    )


def get_on_sale(listing_id: Any) -> AgentListing:
    try:
        pk = UUID(str(listing_id))
    except ValueError:
        pk = None
    listing = on_sale().filter(pk=pk).first() if pk else None
    if listing is None:
        raise DomainError("not_found", "Not found.", 404)
    return listing


def live_version(listing: AgentListing) -> AgentListingVersion:
    assert listing.published_version is not None  # noqa: S101 - callers hold a listing from `on_sale`
    return listing.published_version


def copy_live_fields(listing: AgentListing) -> None:
    """On approval: put the searchable content of the new version on the listing row."""
    version = live_version(listing)
    content = version.content
    vector = (
        SearchVector(Value(content["title"]), weight="A", config="english")
        + SearchVector(Value(Category(content["category"]).label), weight="B", config="english")
        + SearchVector(Value(content["description"]), weight="C", config="english")
    )
    AgentListing.objects.filter(pk=listing.pk).update(
        live_category=content["category"],
        live_delivery=content["delivery"],
        live_price_minor=version.price_minor,
        search_vector=vector,
        # Kept from the first approval, so that editing a listing doesn't move it to the top of "newest".
        first_published_at=listing.first_published_at or version.published_at,
    )


# --- Query parameters ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Params:
    q: str
    category: str
    delivery: str
    price_min: int | None
    price_max: int | None
    min_rating: str
    sort: str

    def fingerprint(self) -> str:
        """A cursor belongs to one query: another filter or sort with the same cursor is refused."""
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:16]


def _decimal(raw: Any) -> Decimal:
    if not isinstance(raw, str):
        raise ValueError("expected a string")
    try:
        return Decimal(raw)
    except InvalidOperation:
        raise ValueError("not a number") from None


Key = tuple[str, bool, Callable[[Any], Any]]  # field, descending, cursor parser
_ID_DESC: Key = ("id", True, parse_cursor_uuid)
SORTS: dict[str, tuple[Key, ...]] = {
    "rating": (("rating_avg", True, _decimal), ("rating_count", True, parse_cursor_int), _ID_DESC),
    "price_asc": (("live_price_minor", False, parse_cursor_int), ("id", False, parse_cursor_uuid)),
    "price_desc": (("live_price_minor", True, parse_cursor_int), _ID_DESC),
    "newest": (("first_published_at", True, parse_cursor_datetime), _ID_DESC),
    "popular": (("run_count", True, parse_cursor_int), _ID_DESC),
}
RELEVANCE: tuple[Key, ...] = (("relevance", True, parse_cursor_int), _ID_DESC)


def _invalid(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _integer(query: QueryDict, name: str, low: int, high: int) -> int | None:
    raw = (query.get(name) or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        value = low - 1
    if not low <= value <= high:
        raise _invalid(name, f"Must be a whole number from {low} to {high}.")
    return value


def _choice(query: QueryDict, name: str, allowed: tuple[str, ...]) -> str:
    value = (query.get(name) or "").strip()
    if value and value not in allowed:
        raise _invalid(name, f"Must be one of: {', '.join(allowed)}.")
    return value


def _rating(query: QueryDict) -> str:
    raw = (query.get("min_rating") or "").strip()
    if not raw:
        return ""
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = Decimal(-1)
    if not value.is_finite() or not 0 <= value <= 5:
        raise _invalid("min_rating", "Must be a number from 0 to 5.")
    return str(value.normalize())


def parse(query: QueryDict) -> Params:
    q = (query.get("q") or "").replace("\x00", "").strip()
    if len(q) > c.QUERY_MAX:
        raise _invalid("q", f"Must be {c.QUERY_MAX} characters or fewer.")
    low, high = _integer(query, "price_min", 0, MAX_AMOUNT), _integer(query, "price_max", 0, MAX_AMOUNT)
    if low is not None and high is not None and low > high:
        raise _invalid("price_min", "Must not be above price_max.")
    return Params(
        q=q,
        category=_choice(query, "category", tuple(Category.values)),
        delivery=_choice(query, "delivery", tuple(Delivery.values)),
        price_min=low,
        price_max=high,
        min_rating=_rating(query),
        sort=_choice(query, "sort", tuple(SORTS)) or ("relevance" if q else "popular"),
    )


# --- Results ------------------------------------------------------------------------------------------------------


def _filtered(params: Params) -> QuerySet[AgentListing]:
    rows = on_sale()
    if params.q:
        query = SearchQuery(params.q, config="english", search_type="websearch")
        rows = rows.filter(search_vector=query)
        if params.sort == "relevance":
            # A whole number, because a float does not survive the trip through the cursor unchanged.
            rank = SearchRank(F("search_vector"), query) * Value(1_000_000.0)
            rows = rows.annotate(relevance=Cast(rank, BigIntegerField()))
    conditions = Q()
    if params.category:
        conditions &= Q(live_category=params.category)
    if params.delivery:
        conditions &= Q(live_delivery=params.delivery)
    if params.price_min is not None:
        conditions &= Q(live_price_minor__gte=params.price_min)
    if params.price_max is not None:
        conditions &= Q(live_price_minor__lte=params.price_max)
    if params.min_rating:
        conditions &= Q(rating_avg__gte=Decimal(params.min_rating))
    return rows.filter(conditions)


def _after(rows: QuerySet[AgentListing], cursor: str, keys: tuple[Key, ...], params: Params) -> QuerySet[AgentListing]:
    raw = KeysetCursor.decode(cursor, expected_len=len(keys) + 1)
    try:
        if raw[0] != params.fingerprint():
            raise ValueError("cursor of another query")
        values = [parser(value) for (_, _, parser), value in zip(keys, raw[1:], strict=True)]
    except (ValueError, TypeError):
        raise DomainError("invalid_cursor", "Invalid cursor.", 400) from None
    later = Q()
    for i, (field, descending, _) in enumerate(keys):
        same = {keys[j][0]: values[j] for j in range(i)}
        later |= Q(**same, **{f"{field}__{'lt' if descending else 'gt'}": values[i]})
    return rows.filter(later)


def _cursor(row: AgentListing, keys: tuple[Key, ...], params: Params) -> str:
    values = [getattr(row, field) for field, _, _ in keys]
    return KeysetCursor.encode([params.fingerprint(), *(str(v) if isinstance(v, Decimal) else v for v in values)])


def search(query: QueryDict) -> dict[str, Any]:
    params = parse(query)
    limit = _integer(query, "limit", 1, MAX_LIMIT) or DEFAULT_LIMIT
    if params.sort == "relevance" and not params.q:
        raise _invalid("sort", "Needs a search text.")
    keys = RELEVANCE if params.sort == "relevance" else SORTS[params.sort]
    rows = _filtered(params)
    if query.get("cursor"):
        rows = _after(rows, str(query["cursor"]), keys, params)
    found = list(rows.order_by(*(f"-{f}" if desc else f for f, desc, _ in keys))[: limit + 1])
    page = found[:limit]
    charging = charging_enabled()
    return {
        "results": [card(row, charging=charging) for row in page],
        "next_cursor": _cursor(page[-1], keys, params) if len(found) > limit else None,
    }


def price_block(version: AgentListingVersion, *, charging: bool) -> dict[str, Any]:
    return {
        "price_minor": version.price_minor,
        "per_run_fee_minor": version.per_run_fee_minor,
        "currency": version.currency,
        "display": None if charging else c.PILOT_DISPLAY,
    }


def card(listing: AgentListing, *, charging: bool) -> dict[str, Any]:
    version = live_version(listing)
    return {
        "id": listing.pk,
        "title": version.content["title"],
        "category": version.content["category"],
        "delivery": version.content["delivery"],
        **price_block(version, charging=charging),
        "rating_avg": listing.rating_avg,
        "rating_count": listing.rating_count,
        "run_count": listing.run_count,
        "seller_name": listing.seller.full_name,
    }


def _samples(version: AgentListingVersion, user: User) -> list[dict[str, Any]]:
    samples = version.content["sample_results"]
    images = Document.objects.in_bulk([s["image_document"] for s in samples if s.get("image_document")])
    rows = []
    for sample in samples:
        image = images.get(UUID(sample["image_document"])) if sample.get("image_document") else None
        url = None
        if image is not None:
            try:
                url, _ = storage.presign_download(image, user)
            except DomainError:  # removed or no longer clean: the rest of the page still works
                url = None
        rows.append({"text": sample.get("text"), "image_url": url})
    return rows


def _seller(seller: User) -> dict[str, Any]:
    headline = EngineerProfile.objects.filter(user=seller).values_list("headline", flat=True).first()
    return {
        "id": seller.pk,
        "name": seller.full_name,
        "headline": headline or "",
        "listing_count": on_sale().filter(seller=seller).count(),
    }


def viewer(listing: AgentListing, user: User) -> dict[str, Any]:
    """What this user can do here. A founder can buy the same agent once more for each of their startups."""
    owned = list(
        Purchase.objects.filter(
            buyer=user,
            listing=listing,
            status__in=(PurchaseStatus.PAID, PurchaseStatus.DELIVERED),
            access_revoked_at__isnull=True,
        ).order_by("-paid_at")
    )
    reason = None
    if listing.seller_id == user.pk:
        reason = "own_listing"
    elif not (allowed := eligibility.check(user)).eligible:
        reason = allowed.reason
    elif owned:
        bought_for = {row.startup_id for row in owned}
        startups = Startup.objects.filter(owner=user).exclude(pk__in=[pk for pk in bought_for if pk])
        if None in bought_for and not startups.exists():
            reason = "already_purchased"
    return {
        "owns": bool(owned),
        "purchase_id": owned[0].pk if owned else None,
        "can_buy": reason is None,
        "reason": reason,
    }


def detail(listing: AgentListing, user: User) -> dict[str, Any]:
    version = live_version(listing)
    content = version.content
    return {
        **card(listing, charging=charging_enabled()),
        "description": content["description"],
        "inputs_schema": content["inputs_schema"],
        "outputs_schema": content["outputs_schema"],
        "samples": _samples(version, user),
        "version": version.version,
        "published_at": version.published_at,
        "seller": _seller(listing.seller),
        "reviews": {"results": [], "next_cursor": None},
        "viewer": viewer(listing, user),
    }
