"""MATCH-F03 API views: GET/PUT /matching/preferences."""

from typing import Any, cast
from uuid import UUID

from django.db import transaction
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.matching.search import parse_search_params, search
from crowdraise.matching.services import ensure_fresh_for_investor, feed, score_detail
from crowdraise.onboarding import profiles
from crowdraise.platform.errors import DomainError
from crowdraise.platform.throttling import GlobalUserThrottle

from .serializers import (
    MatchingFeedResponseSerializer,
    MatchingPreferencesInputSerializer,
    MatchingPreferencesResponseSerializer,
    MatchingSearchResponseSerializer,
    ScoreDetailResponseSerializer,
)

_REQUIRED_PREF_FIELDS = (
    "industries",
    "stages",
    "ticket_min_minor",
    "ticket_max_minor",
    "currency",
    "risk_appetite",
)
_REQUIRED_PREF_SET = frozenset(_REQUIRED_PREF_FIELDS)


def _preferences_payload(user: User) -> dict[str, Any]:
    prefs = profiles.get_investor_preferences(user)
    pct, missing = profiles.completeness_of(user)
    if prefs is None:
        return {
            "industries": [],
            "stages": [],
            "ticket_min_minor": None,
            "ticket_max_minor": None,
            "currency": "USD",
            "risk_appetite": None,
            "profile_completeness_pct": pct,
            "profile_complete": pct == 100,
            "missing_fields": missing,
        }
    return {
        "industries": list(prefs.industries),
        "stages": list(prefs.stages),
        "ticket_min_minor": prefs.ticket_min_minor,
        "ticket_max_minor": prefs.ticket_max_minor,
        "currency": prefs.currency or "USD",
        "risk_appetite": prefs.risk_appetite,
        "profile_completeness_pct": pct,
        "profile_complete": pct == 100,
        "missing_fields": missing,
    }


def _validate_put_shape(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"non_field_errors": ["Must be a JSON object."]}}
        )
    errors: dict[str, list[str]] = {}
    for field in _REQUIRED_PREF_FIELDS:
        if field not in raw:
            errors[field] = ["This field is required."]
    for key in raw:
        if key not in _REQUIRED_PREF_SET:
            errors[str(key)] = ["Unknown field."]
    if errors:
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": errors})

    currency_val = raw["currency"]
    if not isinstance(currency_val, str) or currency_val.strip().upper() != "USD":
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"currency": ["Only USD is supported."]}}
        )

    return {field: raw[field] for field in _REQUIRED_PREF_FIELDS}


_PREFS_EXAMPLE = OpenApiExample(
    "Preferences",
    value={
        "industries": ["fintech", "saas"],
        "stages": ["mvp", "early_revenue"],
        "ticket_min_minor": 2500000,
        "ticket_max_minor": 25000000,
        "currency": "USD",
        "risk_appetite": "medium",
        "profile_completeness_pct": 85,
        "profile_complete": False,
        "missing_fields": ["portfolio_history"],
    },
    response_only=True,
)

_VALIDATION_ERROR_EXAMPLE = OpenApiExample(
    "Validation error",
    value={
        "error": {
            "code": "validation_error",
            "message": "Invalid input.",
            "details": {"fields": {"ticket_min_minor": ["Minimum ticket must not exceed maximum ticket."]}},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    response_only=True,
)

_FORBIDDEN_ROLE_EXAMPLE = OpenApiExample(
    "Forbidden role",
    value={
        "error": {
            "code": "forbidden_role",
            "message": "Your account type can't do this.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    response_only=True,
)


class MatchingPreferencesView(APIView):
    throttle_classes = [GlobalUserThrottle]

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @extend_schema(
        operation_id="matching_preferences_get",
        responses={
            200: OpenApiResponse(response=MatchingPreferencesResponseSerializer, examples=[_PREFS_EXAMPLE]),
            403: OpenApiResponse(description="Forbidden role", examples=[_FORBIDDEN_ROLE_EXAMPLE]),
        },
    )
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        return Response(_preferences_payload(user))

    @extend_schema(
        operation_id="matching_preferences_put",
        request=MatchingPreferencesInputSerializer,
        responses={
            200: OpenApiResponse(response=MatchingPreferencesResponseSerializer, examples=[_PREFS_EXAMPLE]),
            400: OpenApiResponse(description="Validation error", examples=[_VALIDATION_ERROR_EXAMPLE]),
            403: OpenApiResponse(description="Forbidden role", examples=[_FORBIDDEN_ROLE_EXAMPLE]),
        },
    )
    def put(self, request: Request) -> Response:
        user = cast("User", request.user)
        cleaned_input = _validate_put_shape(request.data)
        before = profiles.get_investor_preferences(user)
        with transaction.atomic():
            profiles.update_profile(user, cleaned_input, actor=user, source="user")
            after = profiles.get_investor_preferences(user)
            if (
                before is None
                or after is None
                or (
                    before.industries,
                    before.stages,
                    before.ticket_min_minor,
                    before.ticket_max_minor,
                    before.currency,
                    before.risk_appetite,
                )
                != (
                    after.industries,
                    after.stages,
                    after.ticket_min_minor,
                    after.ticket_max_minor,
                    after.currency,
                    after.risk_appetite,
                )
            ):
                transaction.on_commit(lambda: ensure_fresh_for_investor(user))
        return Response(_preferences_payload(user))


def _parse_limit(raw: str | None) -> int:
    if raw is None or raw == "":
        return 20
    try:
        val = int(raw)
    except ValueError:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"limit": ["Must be an integer between 1 and 100."]}}
        ) from None
    if val < 1 or val > 100:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"limit": ["Must be between 1 and 100."]}}
        )
    return val


def _parse_bool_param(raw: str | None, name: str, *, default: bool) -> bool:
    if raw is None or raw == "":
        return default
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise DomainError("validation_error", "Invalid input.", 400, {"fields": {name: ["Must be 'true' or 'false'."]}})


_FEED_EXAMPLE = OpenApiExample(
    "Feed",
    value={
        "results": [
            {
                "startup_id": "11111111-1111-1111-1111-111111111111",
                "name": "PayGrid",
                "tagline": "Instant B2B treasury rails",
                "industry": "fintech",
                "stage": "mvp",
                "funding_ask_minor": 10000000,
                "currency": "USD",
                "equity_offered_pct": "10.00",
                "score": 90,
                "match_pct": 90,
                "has_live_poc": True,
                "published_at": "2026-12-01T12:00:00+00:00",
            }
        ],
        "next_cursor": None,
        "meta": {
            "disclaimer": "Match % reflects your stated preferences only. It is not investment advice.",
            "advisory_scope": "information_only",
            "ai_generated": False,
            "profile_completeness_pct": 85,
            "profile_complete": False,
            "scores_refreshing": False,
            "accreditation_status": "none",
        },
    },
    response_only=True,
)

_INVALID_CURSOR_EXAMPLE = OpenApiExample(
    "Invalid cursor",
    value={
        "error": {
            "code": "invalid_cursor",
            "message": "Invalid cursor.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    response_only=True,
)


class MatchingFeedView(APIView):
    throttle_classes = [GlobalUserThrottle]

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @extend_schema(
        operation_id="matching_feed",
        parameters=[
            OpenApiParameter("cursor", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("limit", int, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("exclude_engaged", bool, OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: OpenApiResponse(response=MatchingFeedResponseSerializer, examples=[_FEED_EXAMPLE]),
            400: OpenApiResponse(
                description="Validation error or invalid cursor",
                examples=[_VALIDATION_ERROR_EXAMPLE, _INVALID_CURSOR_EXAMPLE],
            ),
            403: OpenApiResponse(description="Forbidden role", examples=[_FORBIDDEN_ROLE_EXAMPLE]),
        },
    )
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        limit = _parse_limit(request.query_params.get("limit"))
        exclude_engaged = _parse_bool_param(
            request.query_params.get("exclude_engaged"),
            "exclude_engaged",
            default=True,
        )
        cursor = request.query_params.get("cursor") or None
        return Response(feed(user, limit=limit, cursor=cursor, exclude_engaged=exclude_engaged))


class MatchingSearchView(APIView):
    throttle_classes = [GlobalUserThrottle]

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @extend_schema(
        operation_id="matching_search",
        parameters=[
            OpenApiParameter("q", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("industry", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("stage", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("ask_min", int, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("ask_max", int, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("equity_min", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("equity_max", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("min_match", int, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("has_poc", bool, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("sort", str, OpenApiParameter.QUERY, required=False, enum=["match", "newest", "ask"]),
            OpenApiParameter("exclude_engaged", bool, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("cursor", str, OpenApiParameter.QUERY, required=False),
            OpenApiParameter("limit", int, OpenApiParameter.QUERY, required=False),
        ],
        responses={
            200: OpenApiResponse(response=MatchingSearchResponseSerializer),
            400: OpenApiResponse(
                description="Validation error or invalid cursor",
                examples=[_VALIDATION_ERROR_EXAMPLE, _INVALID_CURSOR_EXAMPLE],
            ),
            403: OpenApiResponse(description="Forbidden role", examples=[_FORBIDDEN_ROLE_EXAMPLE]),
        },
    )
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        params = parse_search_params(request.query_params)
        return Response(search(user, params))


_SCORE_DETAIL_EXAMPLE = OpenApiExample(
    "Score detail",
    value={
        "startup_id": "11111111-1111-1111-1111-111111111111",
        "score": 65,
        "breakdown": {"industry": 1.0, "stage": 1.0, "range": 0.0, "risk": 0.5},
        "weights": {"industry": 35, "stage": 20, "range": 25, "risk": 20},
        "weights_version": "w1",
        "neutral_factors": [],
        "reasons": [
            "Industry matches your preferences (fintech).",
            "Stage matches your preferences (mvp).",
            "Funding ask USD 500,000.00 is outside your ticket range USD 25,000.00–USD 250,000.00.",
            "Stage risk is high and your risk appetite is medium (50% fit on this factor).",
        ],
        "profile_completeness_pct": 85,
        "profile_complete": False,
        "disclaimer": "Match % reflects your stated preferences only. It is not investment advice.",
        "advisory_scope": "information_only",
        "ai_generated": False,
    },
    response_only=True,
)

_NOT_FOUND_EXAMPLE = OpenApiExample(
    "Not found",
    value={
        "error": {
            "code": "not_found",
            "message": "Not found.",
            "details": {},
            "request_id": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
        }
    },
    response_only=True,
)


class MatchingScoreDetailView(APIView):
    throttle_classes = [GlobalUserThrottle]

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @extend_schema(
        operation_id="matching_startup_score",
        responses={
            200: OpenApiResponse(response=ScoreDetailResponseSerializer, examples=[_SCORE_DETAIL_EXAMPLE]),
            403: OpenApiResponse(description="Forbidden role", examples=[_FORBIDDEN_ROLE_EXAMPLE]),
            404: OpenApiResponse(description="Not found", examples=[_NOT_FOUND_EXAMPLE]),
        },
    )
    def get(self, request: Request, startup_id: UUID) -> Response:
        user = cast("User", request.user)
        return Response(score_detail(user, startup_id))
