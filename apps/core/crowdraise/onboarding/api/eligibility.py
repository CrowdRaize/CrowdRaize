"""`GET /onboarding/eligibility` (ONBD-F08)."""

from typing import Any, cast

from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import serializers
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.onboarding import eligibility


class EligibilitySerializer(serializers.Serializer[Any]):
    eligible = serializers.BooleanField()
    reason = serializers.CharField(allow_null=True)
    country = serializers.CharField(allow_null=True)
    state = serializers.CharField(allow_blank=True)
    supported_countries = serializers.ListField(child=serializers.CharField())
    message = serializers.CharField(allow_null=True)


class EligibilityView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.UNASSIGNED, Role.FOUNDER, Role.INVESTOR, Role.ENGINEER)()]

    @extend_schema(
        responses=EligibilitySerializer,
        examples=[
            OpenApiExample(
                "country_not_supported",
                value={
                    "eligible": False,
                    "reason": "country_not_supported",
                    "country": "PK",
                    "state": "",
                    "supported_countries": ["US"],
                    "message": eligibility.MESSAGES["country_not_supported"],
                },
                response_only=True,
            )
        ],
        operation_id="onboarding_eligibility",
    )
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        result = eligibility.check(user)
        return Response(
            {
                "eligible": result.eligible,
                "reason": result.reason,
                "country": result.country,
                "state": eligibility.state_of(user),
                "supported_countries": list(result.supported_countries),
                "message": eligibility.MESSAGES[result.reason] if result.reason else None,
            }
        )
