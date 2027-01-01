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
from crowdraise.ledger.models import Posting
from crowdraise.marketplace import (
    access,
    browse,
    buying,
    credits,
    downloads,
    refunds,
    review,
    reviews,
    runs,
    seller_payouts,
    services,
)
from crowdraise.marketplace.api import serializers as s
from crowdraise.marketplace.models import (
    AgentListing,
    AgentRun,
    Category,
    Delivery,
    ListingStatus,
    Purchase,
    PurchaseStatus,
    Review,
)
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
        paginator = CursorPagination()
        page = paginator.paginate_queryset(reviews.visible(listing), request, view=self) or []
        first_page = paginator.get_paginated_response(page).data
        detail = {**browse.detail(listing, cast("User", request.user)), "reviews": first_page}
        return Response(s.ListingDetailSerializer(detail).data)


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


class PurchaseView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_purchase_detail",
        responses={200: s.PurchaseDetailSerializer},
        examples=[NOT_FOUND],
        description="One of my agents, with the form of the version I bought. Poll it after a checkout until `status` "
        "is `paid`.",
    )
    def get(self, request: Request, purchase_id: str) -> Response:
        purchase = access.find(cast("User", request.user), purchase_id)
        if purchase is None:
            raise access.not_found()
        return Response(s.PurchaseDetailSerializer(purchase).data)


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


# --- MKT-F06: credits ---------------------------------------------------------------------------------------------

CHARGING_DISABLED = error_example(
    "charging_disabled", "Credits are not sold during the pilot. Runs are free.", {}, "409"
)
NO_CREDITS = error_example(
    "insufficient_credits",
    "You don't have enough credits. Top up and try again.",
    {"available_minor": 50, "needed_minor": 100, "currency": "USD"},
    "402",
)


class CreditsView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_credits",
        responses={200: s.CreditsSerializer},
        description="What is left to spend. A returned payment can make the balance negative.",
    )
    def get(self, request: Request) -> Response:
        return Response(s.CreditsSerializer(credits.overview(cast("User", request.user))).data)


class CreditHistoryView(ListAPIView[Posting]):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)
    serializer_class = s.CreditHistorySerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[Posting]:
        return credits.history(cast("User", self.request.user))

    @schema(
        operation_id="marketplace_credits_history",
        responses={200: s.CreditHistorySerializer(many=True)},
        description="Every change of the balance, newest first.",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class CreditTopUpView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (PaymentUserThrottle,)

    @schema(
        operation_id="marketplace_credits_top_up",
        request=s.TopUpInputSerializer,
        responses={200: s.TopUpSerializer},
        examples=[KEY_REQUIRED, NOT_ELIGIBLE, CHARGING_DISABLED, PAYMENTS_DOWN],
        description="Send the user to `checkout_url`. The credits arrive when the payment is confirmed. They can't be "
        "paid out or given to somebody else.",
    )
    @idempotent()
    def post(self, request: Request) -> Response:
        body = s.TopUpInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(s.TopUpSerializer(credits.top_up(cast("User", request.user), **body.validated_data)).data)


# --- MKT-F07: hosted runs -----------------------------------------------------------------------------------------

RUN_QUOTA = error_example(
    "run_quota_exceeded",
    "You have reached the limit of runs for now.",
    {"scope": "purchase_day", "limit": 50, "resets_at": "2027-01-03T00:00:00Z", "retry_after": 3600},
    "429",
)


class PurchaseRunsView(ListAPIView[AgentRun]):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)
    serializer_class = s.RunRowSerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[AgentRun]:
        user = cast("User", self.request.user)
        try:
            pk = UUID(str(self.kwargs["purchase_id"]))
        except ValueError:
            raise access.not_found() from None
        if not access.purchases_of(user).filter(pk=pk).exists():
            raise access.not_found()
        return runs.runs_of(user).filter(purchase_id=pk)

    @schema(
        operation_id="marketplace_runs",
        responses={200: s.RunRowSerializer(many=True)},
        examples=[NOT_FOUND],
        description="Runs of one purchase, newest first, without inputs and outputs.",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @schema(
        operation_id="marketplace_run_create",
        request=s.RunInputSerializer,
        responses={202: s.RunStartedSerializer},
        examples=[
            KEY_REQUIRED,
            error_example(
                "validation_error", "Invalid input.", {"fields": {"topic": ["This field is required."]}}, "400"
            ),
            NO_CREDITS,
            NOT_FOUND,
            error_example("not_hosted", "This agent is a download. It doesn't run on CrowdRaise.", {}, "409"),
            error_example("listing_suspended", "This agent is suspended.", {}, "409"),
            error_example(
                "run_limit_concurrent",
                "Two runs of this agent are still going. Wait for one to finish.",
                {"limit": 2},
                "409",
            ),
            RUN_QUOTA,
            error_example(
                "ai_paused_budget",
                "Agents are paused because the monthly AI budget is nearly used up.",
                {"until": "2027-02-01T00:00:00Z"},
                "503",
            ),
        ],
        description="Starts the agent in the background; follow the job, then read the run. The fee is taken only when "
        "the run succeeds.",
    )
    @idempotent()
    def post(self, request: Request, purchase_id: str) -> Response:
        body = s.RunInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        run = runs.start(cast("User", request.user), purchase_id, body.validated_data["inputs"])
        return Response(s.RunStartedSerializer(run).data, status=202)


class RunView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_run_detail",
        responses={200: s.RunSerializer},
        examples=[NOT_FOUND],
        description="One run with its inputs and outputs. Only the buyer can read it.",
    )
    def get(self, request: Request, run_id: str) -> Response:
        return Response(s.RunSerializer(runs.get_run(cast("User", request.user), run_id)).data)


# --- MKT-F08: reviews ---------------------------------------------------------------------------------------------

BAD_RATING = error_example(
    "validation_error", "Invalid input.", {"fields": {"rating": ["A whole number from 1 to 5."]}}, "400"
)


class ReviewsView(ListAPIView[Review]):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)
    serializer_class = s.ReviewSerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[Review]:
        return reviews.visible(browse.get_on_sale(self.kwargs["listing_id"]))

    @schema(
        operation_id="marketplace_reviews",
        responses={200: s.ReviewSerializer(many=True)},
        examples=[NOT_FOUND],
        description="Reviews by buyers who used the agent, newest first.",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @schema(
        operation_id="marketplace_review_create",
        request=s.ReviewInputSerializer,
        responses={201: s.ReviewSerializer},
        examples=[
            BAD_RATING,
            error_example("review_not_allowed", "You can review an agent after you have used it.", {}, "403"),
            NOT_FOUND,
            error_example(
                "already_reviewed",
                "You already reviewed this agent.",
                {"review_id": "0d9f2c1e-6b7a-4c3d-8e5f-1a2b3c4d5e6f"},
                "409",
            ),
        ],
        description="One review for each purchase, after a download or a successful run. `text` is plain text.",
    )
    def post(self, request: Request, listing_id: str) -> Response:
        body = s.ReviewInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = reviews.create(cast("User", request.user), listing_id, **body.validated_data)
        return Response(s.ReviewSerializer(row).data, status=201)


class ReviewView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_review_update",
        request=s.ReviewPatchSerializer,
        responses={200: s.ReviewSerializer},
        examples=[
            BAD_RATING,
            NOT_FOUND,
            error_example("review_hidden", "This review was hidden by a moderator and can't be changed.", {}, "409"),
        ],
        description="Change your own review.",
    )
    def patch(self, request: Request, review_id: str) -> Response:
        body = s.ReviewPatchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(
            s.ReviewSerializer(reviews.update(cast("User", request.user), review_id, **body.validated_data)).data
        )


# --- MKT-F09: seller earnings -------------------------------------------------------------------------------------


class SellerEarningsView(APIView):
    permission_classes = (IsActiveUser, ENGINEER)
    throttle_classes = (GlobalUserThrottle,)

    @schema(
        operation_id="marketplace_seller_earnings",
        responses={200: s.EarningsSerializer},
        examples=[FORBIDDEN],
        description="What my agents earned. Payouts go out on Mondays to the account from `/payouts/onboarding`.",
    )
    def get(self, request: Request) -> Response:
        return Response(s.EarningsSerializer(seller_payouts.earnings(cast("User", request.user))).data)


# --- MKT-F10: refunds ---------------------------------------------------------------------------------------------


class PurchaseRefundView(APIView):
    permission_classes = (IsActiveUser,)
    throttle_classes = (PaymentUserThrottle,)

    @schema(
        operation_id="marketplace_purchase_refund",
        request=s.RefundInputSerializer,
        responses={200: s.RefundSerializer},
        examples=[
            KEY_REQUIRED,
            NOT_FOUND,
            error_example(
                "refund_not_allowed",
                "You downloaded this agent, so it can't be refunded.",
                {"reason": "downloaded"},
                "409",
            ),
            error_example(
                "dispute_open",
                "CrowdRaise is reviewing your dispute first.",
                {"dispute_id": "0d9f2c1e-6b7a-4c3d-8e5f-1a2b3c4d5e6f"},
                "409",
            ),
            error_example("purchase_refunded", "This purchase was already refunded.", {}, "409"),
        ],
        description="Full refund within 14 days of an agent you haven't used. Access ends at once, also while the "
        "money is still `pending`. `reason` in the error is `window`, `downloaded`, `used` or `active_run`.",
    )
    @idempotent()
    def post(self, request: Request, purchase_id: str) -> Response:
        body = s.RefundInputSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        refund = refunds.request_refund(cast("User", request.user), purchase_id, body.validated_data["reason"])
        return Response(s.RefundSerializer(refund).data)
