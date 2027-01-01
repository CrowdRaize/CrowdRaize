from typing import Any, cast
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiExample, OpenApiParameter
from rest_framework.generics import ListAPIView
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import (
    ADMIN_BASE_PERMISSIONS,
    FORBIDDEN_ROLE_MESSAGE,
    HasAdminPermission,
    HasRole,
    IsActiveUser,
)
from crowdraise.auth.serializers import error_example
from crowdraise.marketplace import access, browse, buying, downloads, review, services
from crowdraise.marketplace.api import serializers as s
from crowdraise.marketplace.models import AgentListing, Category, Delivery, ListingStatus, Purchase, PurchaseStatus
from crowdraise.onboarding.api.docs import schema
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import GlobalUserThrottle, PaymentUserThrottle

ENGINEER = HasRole(Role.ENGINEER)

FORBIDDEN = error_example("forbidden_role", FORBIDDEN_ROLE_MESSAGE, {}, "403")
NOT_FOUND = error_example("not_found", "Not found.", {}, "404")
INVALID = error_example(
    "validation_error",
    "Invalid input.",
    {"fields": {"inputs_schema": ["properties.address.type: must be one of: string, number, integer, boolean."]}},
    "400",
)
INCOMPLETE = error_example(
    "validation_error",
    "Invalid input.",
    {"fields": {"outputs_schema": ["Add this before you submit the listing."]}},
    "400",
)
FILE_NOT_READY = error_example("file_not_ready", "The file is not ready yet.", {"scan_status": "pending"}, "409")
LOCKED = error_example("listing_locked", "This listing can't be edited right now.", {"status": "pending_review"}, "409")
VERSION_CONFLICT = error_example(
    "version_conflict",
    "This record was changed by someone else. Reload and try again.",
    {"current_version": 4},
    "409",
)
NOT_DRAFT = error_example(
    "listing_not_draft", "Only a draft that was never published can be deleted.", {"status": "published"}, "409"
)
CANNOT_SUBMIT = error_example(
    "invalid_status_transition",
    "This listing can't be submitted right now.",
    {"from": "suspended", "to": "pending_review"},
    "409",
)
CANNOT_UNPUBLISH = error_example(
    "invalid_status_transition",
    "Only a published listing can be unpublished.",
    {"from": "draft", "to": "unpublished"},
    "409",
)
_FIELD = {"type": "string", "title": "Topic", "maxLength": 200}
CREATE_REQUEST = OpenApiExample(
    "hosted_listing",
    value={
        "title": "Launch post writer",
        "category": "social_media",
        "delivery": "hosted",
        "description": "Writes three launch posts from one topic.",
        "inputs_schema": {"type": "object", "properties": {"topic": _FIELD}, "required": ["topic"]},
        "outputs_schema": {"type": "object", "properties": {"post": {"type": "string"}}, "required": ["post"]},
        "sample_results": [{"text": "Today we are opening the doors."}],
        "price_minor": 4900,
        "per_run_fee_minor": 100,
        "hosted": {
            "system_prompt": "You write short, factual launch posts for startups.",
            "tools": ["social_post_draft"],
            "model": "standard",
            "max_tokens_per_run": 2000,
        },
    },
    request_only=True,
)


class _SellerView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), ENGINEER()]


def _detail(listing: AgentListing, status: int = 200) -> Response:
    return Response(s.SellerListingSerializer(listing).data, status=status)


class SellerListingsView(_SellerView, ListAPIView[AgentListing]):
    serializer_class = s.SellerListingCardSerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[AgentListing]:
        return services.seller_listings(cast("User", self.request.user))

    @schema(
        operation_id="marketplace_seller_listing_list",
        responses={200: s.SellerListingCardSerializer(many=True)},
        examples=[FORBIDDEN],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @schema(
        operation_id="marketplace_seller_listing_create",
        request=s.ListingInputSerializer,
        responses={201: s.SellerListingSerializer},
        examples=[CREATE_REQUEST, INVALID, FORBIDDEN, FILE_NOT_READY],
        description="Create a draft. Only `title`, `category` and `delivery` are needed until it is submitted.",
    )
    @idempotent(required=False)
    def post(self, request: Request) -> Response:
        body = s.ListingInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return _detail(services.create_listing(cast("User", request.user), dict(body.validated_data)), 201)


class SellerListingView(_SellerView):
    @schema(
        operation_id="marketplace_seller_listing_retrieve",
        responses={200: s.SellerListingSerializer},
        examples=[FORBIDDEN, NOT_FOUND],
    )
    def get(self, request: Request, listing_id: str) -> Response:
        return _detail(services.get_owned(cast("User", request.user), listing_id))

    @schema(
        operation_id="marketplace_seller_listing_update",
        request=s.ListingPatchSerializer,
        responses={200: s.SellerListingSerializer},
        examples=[INVALID, FORBIDDEN, NOT_FOUND, LOCKED, VERSION_CONFLICT, FILE_NOT_READY],
        description="Change the working copy. A published version stays on sale unchanged until the edit is submitted "
        "and approved. Changing `delivery` drops the hosted settings or the package of the old type.",
    )
    def patch(self, request: Request, listing_id: str) -> Response:
        user = cast("User", request.user)
        services.get_owned(user, listing_id)  # 404 before any validation message
        body = s.ListingPatchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        version = data.pop("version")
        return _detail(services.update_listing(user, listing_id, data, version=version))

    @schema(
        operation_id="marketplace_seller_listing_delete",
        responses={204: None},
        examples=[FORBIDDEN, NOT_FOUND, NOT_DRAFT],
    )
    def delete(self, request: Request, listing_id: str) -> Response:
        services.delete_listing(cast("User", request.user), listing_id)
        return Response(status=204)


class SellerListingSubmitView(_SellerView):
    @schema(
        operation_id="marketplace_seller_listing_submit",
        request=None,
        responses={200: s.SellerListingSerializer},
        examples=[INCOMPLETE, FORBIDDEN, NOT_FOUND, CANNOT_SUBMIT],
    )
    def post(self, request: Request, listing_id: str) -> Response:
        return _detail(services.submit_listing(cast("User", request.user), listing_id))


class SellerListingUnpublishView(_SellerView):
    @schema(
        operation_id="marketplace_seller_listing_unpublish",
        request=None,
        responses={200: s.SellerListingSerializer},
        examples=[FORBIDDEN, NOT_FOUND, CANNOT_UNPUBLISH],
    )
    def post(self, request: Request, listing_id: str) -> Response:
        return _detail(services.unpublish_listing(cast("User", request.user), listing_id))


# --- MKT-F02: Admin review ----------------------------------------------------------------------------------------

REVIEWER = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission(review.AREA))
NO_PERMISSION = error_example("forbidden_role", "You don't have the marketplace permission.", {}, "403")
BAD_STATUS = error_example("validation_error", "Invalid input.", {"fields": {"status": ["Unknown status."]}}, "400")
BAD_REASON = error_example(
    "validation_error", "Invalid input.", {"fields": {"reason": ["Enter 10 to 2000 characters."]}}, "400"
)
KEY_REQUIRED = error_example("idempotency_key_required", "The Idempotency-Key header is required.", {}, "400")
CANNOT_DECIDE = error_example(
    "invalid_status_transition",
    "This listing is published, so you can't approve it.",
    {"from": "published", "to": "published"},
    "409",
)
SELLER_NOT_ACTIVE = error_example("seller_not_active", "The seller's account is not active.", {}, "409")
FILE_NOT_AVAILABLE = error_example(
    "file_not_available", "A file of this listing is missing or not clean. Reject the listing.", {}, "409"
)


class QueuePagination(CursorPagination):
    ordering = ("submitted_at", "id")


class AdminListingsView(ListAPIView[AgentListing]):
    permission_classes = REVIEWER
    serializer_class = s.AdminListingCardSerializer
    pagination_class = QueuePagination

    def get_queryset(self) -> QuerySet[AgentListing]:
        status = self.request.query_params.get("status") or ListingStatus.PENDING_REVIEW
        if status not in review.REVIEWABLE:
            raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"status": ["Unknown status."]}})
        return review.queue(status)

    @schema(
        operation_id="admin_marketplace_listings",
        parameters=[
            OpenApiParameter("status", str, enum=list(review.REVIEWABLE), description="Default `pending_review`.")
        ],
        responses={200: s.AdminListingCardSerializer(many=True)},
        examples=[BAD_STATUS, NO_PERMISSION],
        description="The review queue, oldest submission first. Drafts that were never submitted are not listed.",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class AdminListingView(APIView):
    permission_classes = REVIEWER

    @schema(
        operation_id="admin_marketplace_listing_detail",
        responses={200: s.AdminListingSerializer},
        examples=[NO_PERMISSION, NOT_FOUND],
        description="The submitted listing, the version on sale (`published_version`) to compare it with, the seller "
        "and the scan result of the package.",
    )
    def get(self, request: Request, listing_id: str) -> Response:
        return Response(s.AdminListingSerializer(review.get(listing_id)).data)


class AdminListingDecisionView(APIView):
    permission_classes = REVIEWER

    @schema(
        operation_id="admin_marketplace_listing_decision",
        request=s.DecisionSerializer,
        responses={200: s.AdminListingCardSerializer},
        examples=[
            OpenApiExample(
                "reject",
                value={"decision": "reject", "reason": "The samples don't match the description.", "version": 3},
                request_only=True,
            ),
            BAD_REASON,
            KEY_REQUIRED,
            NO_PERMISSION,
            NOT_FOUND,
            CANNOT_DECIDE,
            VERSION_CONFLICT,
            SELLER_NOT_ACTIVE,
            FILE_NOT_AVAILABLE,
        ],
        description="Approve or reject a listing in `pending_review`, suspend a `published` one, or reinstate a "
        "`suspended` one. Rejecting an edit leaves the earlier version on sale.",
    )
    @idempotent()
    def post(self, request: Request, listing_id: str) -> Response:
        listing = review.get(listing_id)
        body = s.DecisionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        listing = review.decide(
            listing,
            data["decision"],
            actor=cast("User", request.user),
            reason=data["reason"],
            version=data.get("version"),
        )
        return Response(s.AdminListingCardSerializer(listing).data)


# --- MKT-F03: browsing --------------------------------------------------------------------------------------------

BAD_FILTER = error_example(
    "validation_error", "Invalid input.", {"fields": {"price_min": ["Must not be above price_max."]}}, "400"
)
BAD_CURSOR = error_example("invalid_cursor", "Invalid cursor.", {}, "400")
_FILTERS = [
    OpenApiParameter("q", str, description="Search text, up to 100 characters."),
    OpenApiParameter("category", str, enum=list(Category.values)),
    OpenApiParameter("delivery", str, enum=list(Delivery.values)),
    OpenApiParameter("price_min", int, description="Minor units."),
    OpenApiParameter("price_max", int, description="Minor units."),
    OpenApiParameter("min_rating", float, description="0 to 5."),
    OpenApiParameter(
        "sort", str, enum=list(browse.SORTS), description="Default: relevance with `q`, otherwise `popular`."
    ),
    OpenApiParameter("cursor", str, description="`next_cursor` of the previous page."),
    OpenApiParameter("limit", int, description="1 to 100, default 20."),
]


class ListingsView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_listings",
        parameters=_FILTERS,
        responses={200: s.ListingPageSerializer},
        examples=[BAD_FILTER, BAD_CURSOR],
        description="Agents on sale. `display` is set while nothing is charged; show it instead of the prices.",
    )
    def get(self, request: Request) -> Response:
        return Response(s.ListingPageSerializer(browse.search(request.query_params)).data)


class ListingView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_listing_detail",
        responses={200: s.ListingDetailSerializer},
        examples=[NOT_FOUND],
        description="Everything a buyer needs, from the version on sale. `viewer` says if you own it or can buy it.",
    )
    def get(self, request: Request, listing_id: str) -> Response:
        listing = browse.get_on_sale(listing_id)
        return Response(s.ListingDetailSerializer(browse.detail(listing, cast("User", request.user))).data)


# --- MKT-F04: buying ----------------------------------------------------------------------------------------------

OWN_LISTING = error_example("own_listing", "You can't buy your own listing.", {}, "409")
ALREADY_PURCHASED = error_example(
    "already_purchased",
    "You already have this agent.",
    {"purchase_id": "0d9f2c1e-6b7a-4c3d-8e5f-1a2b3c4d5e6f"},
    "409",
)
NOT_ELIGIBLE = error_example(
    "country_not_supported",
    "Investing and fundraising on CrowdRaise are currently available to US residents only.",
    {"country": "FR", "supported_countries": ["US"]},
    "403",
)
PAYMENTS_DOWN = error_example("provider_unavailable", "Payments are unavailable right now. Try again.", {}, "503")


class BuyView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (PaymentUserThrottle,)

    @schema(
        operation_id="marketplace_buy",
        request=s.BuySerializer,
        responses={200: s.CheckoutSerializer},
        examples=[KEY_REQUIRED, NOT_ELIGIBLE, NOT_FOUND, OWN_LISTING, ALREADY_PURCHASED, PAYMENTS_DOWN],
        description="Send the buyer to `checkout_url`. Access starts when the payment is confirmed (`status` becomes "
        "`paid`), not when the buyer comes back. Without a payment the purchase is `paid` at once and `checkout_url` "
        "is null. Buying again after a failed or abandoned payment continues the same purchase.",
    )
    @idempotent()
    def post(self, request: Request, listing_id: str) -> Response:
        body = s.BuySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        purchase = buying.buy(cast("User", request.user), listing_id, **body.validated_data)
        return Response(s.CheckoutSerializer(purchase).data)


class PurchasesView(ListAPIView[Purchase]):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)
    serializer_class = s.PurchaseSerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[Purchase]:
        rows = access.purchases_of(cast("User", self.request.user)).exclude(status=PurchaseStatus.EXPIRED)
        raw = self.request.query_params.get("startup_id")
        if not raw:
            return rows
        try:
            return rows.filter(startup_id=UUID(raw))
        except ValueError:
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"startup_id": ["Must be a valid UUID."]}}
            ) from None

    @schema(
        operation_id="marketplace_purchases",
        parameters=[OpenApiParameter("startup_id", UUID, description="Only agents bought for this startup.")],
        responses={200: s.PurchaseSerializer(many=True)},
        examples=[
            error_example(
                "validation_error", "Invalid input.", {"fields": {"startup_id": ["Must be a valid UUID."]}}, "400"
            )
        ],
        description="My agents, newest first.",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


# --- MKT-F05: downloads -------------------------------------------------------------------------------------------


class PurchaseDownloadView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_purchase_download",
        parameters=[
            OpenApiParameter(
                "version", str, enum=["latest"], description="The newest version instead of the bought one."
            )
        ],
        responses={200: s.DownloadSerializer},
        examples=[
            NOT_FOUND,
            error_example("not_portable", "This agent runs on CrowdRaise and has no download.", {}, "409"),
            error_example(
                "file_not_available", "This file can't be downloaded right now. We're looking into it.", {}, "409"
            ),
        ],
        description="A link that works for 5 minutes. Asking for a link counts as downloading the agent, which ends "
        "the right to a refund.",
    )
    def get(self, request: Request, purchase_id: str) -> Response:
        wanted = request.query_params.get("version") or ""
        if wanted not in ("", "latest"):
            raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"version": ["Must be latest."]}})
        link = downloads.download(cast("User", request.user), purchase_id, latest=wanted == "latest")
        return Response(s.DownloadSerializer(link).data, headers={"Cache-Control": "no-store"})
