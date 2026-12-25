"""Endpoints under `/internal/`: called by other services with a service JWT, never by browsers."""

from typing import cast
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.service_auth import IsService, ServiceJWTAuthentication
from crowdraise.platform.service_jwt import Claims


class PingSerializer(serializers.Serializer[None]):
    ok = serializers.BooleanField()
    iss = serializers.CharField()


class PingView(APIView):
    authentication_classes = (ServiceJWTAuthentication,)
    permission_classes = (IsService,)

    @extend_schema(responses=PingSerializer, operation_id="internal_ping", exclude=True)
    def get(self, request: Request) -> Response:
        claims = cast("Claims", request.auth)  # IsService guarantees it
        return Response({"ok": True, "iss": claims.iss})


class AuthorizeRequestSerializer(serializers.Serializer[None]):
    user_id = serializers.UUIDField()
    channel = serializers.CharField(max_length=200)
    tv = serializers.IntegerField(required=False, min_value=0, help_text="The token's `tv`; missing means current.")


class AuthorizeResponseSerializer(serializers.Serializer[None]):
    allowed = serializers.BooleanField()
    reason = serializers.CharField(required=False, help_text="`token_revoked` when the token version is stale.")


class RealtimeAuthorizeView(APIView):
    """May this user subscribe to this channel? Only the real-time gateway asks. Unknown things are `allowed: false`."""

    authentication_classes = (ServiceJWTAuthentication,)
    permission_classes = (IsService,)

    @extend_schema(
        request=AuthorizeRequestSerializer,
        responses=AuthorizeResponseSerializer,
        operation_id="internal_rt_authorize",
        exclude=True,
    )
    def post(self, request: Request) -> Response:
        claims = cast("Claims", request.auth)
        if claims.iss != "realtime":
            raise DomainError("forbidden", "Only the real-time gateway may call this endpoint.", 403)
        data = AuthorizeRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user_id: UUID = data.validated_data["user_id"]
        allowed, reason = rt.authorize_detailed(user_id, data.validated_data["channel"], data.validated_data.get("tv"))
        return Response({"allowed": allowed, **({"reason": reason} if reason else {})})
