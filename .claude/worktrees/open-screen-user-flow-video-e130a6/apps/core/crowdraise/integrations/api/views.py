from typing import Any, cast
from uuid import UUID

from django.http import HttpResponseRedirect
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.integrations import grants, progress, services
from crowdraise.integrations.api import serializers as s
from crowdraise.platform.errors import DomainError
from crowdraise.platform.service_auth import IsService, ServiceJWTAuthentication
from crowdraise.platform.service_jwt import Claims
from crowdraise.platform.throttling import AuthIPThrottle, GlobalUserThrottle


class OAuthStartView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="integrations_oauth_start", request=s.OAuthStartSerializer, responses={200: dict})
    def post(self, request: Request) -> Response:
        body = s.OAuthStartSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        url = services.start_oauth(
            cast("User", request.user),
            provider=body.validated_data["provider"],
            startup_id=body.validated_data["startup_id"],
        )
        return Response({"authorize_url": url})


class OAuthCallbackView(APIView):
    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [AuthIPThrottle]

    @extend_schema(
        operation_id="integrations_oauth_callback",
        parameters=[OpenApiParameter(n, str) for n in ("code", "state", "error")],
        responses={302: None},
    )
    def get(self, request: Request) -> HttpResponseRedirect:
        target = services.handle_callback(
            code=request.query_params.get("code", ""),
            state=request.query_params.get("state", ""),
            error=request.query_params.get("error", ""),
        )
        response = HttpResponseRedirect(target)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


class ConnectionListView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="integrations_list",
        parameters=[OpenApiParameter("startup_id", str, required=True)],
        responses=s.IntegrationSerializer(many=True),
    )
    def get(self, request: Request) -> Response:
        startup_id = request.query_params.get("startup_id")
        if not startup_id:
            raise ValidationError({"startup_id": ["This field is required."]})
        rows = services.list_for_startup(cast("User", request.user), startup_id)
        return Response({"results": s.IntegrationSerializer(rows, many=True).data, "next_cursor": None})


class ConnectionDetailView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]

    @extend_schema(operation_id="integrations_disconnect", responses={204: None})
    def delete(self, request: Request, integration_id: str) -> Response:
        services.disconnect(cast("User", request.user), integration_id)
        return Response(status=204)


class ConnectionResourcesView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="integrations_resources", responses=s.ResourceSerializer(many=True))
    def get(self, request: Request, integration_id: str) -> Response:
        rows = services.list_resources(cast("User", request.user), integration_id)
        return Response({"results": rows, "next_cursor": None})

    @extend_schema(
        operation_id="integrations_resources_set", request=s.ResourceIdsSerializer, responses=s.IntegrationSerializer
    )
    def put(self, request: Request, integration_id: str) -> Response:
        body = s.ResourceIdsSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = services.set_resources(cast("User", request.user), integration_id, body.validated_data["resource_ids"])
        return Response(s.IntegrationSerializer(row).data)


class ConnectionSyncView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]

    @extend_schema(operation_id="integrations_sync", request=None, responses={202: dict})
    def post(self, request: Request, integration_id: str) -> Response:
        services.request_sync(cast("User", request.user), integration_id)
        return Response({"status": "queued"}, status=202)


class GrantRedeemView(APIView):
    """Internal: the AI service trades a single-use grant for the workspace token (service JWT, issuer `ai`)."""

    authentication_classes = (ServiceJWTAuthentication,)
    permission_classes = (IsService,)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if cast("Claims", request.auth).iss != "ai":
            raise DomainError("forbidden", "Only the AI service may call this endpoint.", 403)

    @extend_schema(exclude=True)
    def post(self, request: Request) -> Response:
        raw = request.data.get("grant") if isinstance(request.data, dict) else None
        if not isinstance(raw, str) or not raw:
            raise DomainError("not_found", "Not found.", 404)
        response = Response(grants.redeem(raw))
        response["Cache-Control"] = "no-store"
        return response


def _viewable_startup(request: Request, startup_id: str) -> UUID:
    user = cast("User", request.user)
    try:
        pk = UUID(str(startup_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    if not progress.can_view(user, pk):
        raise DomainError("not_found", "Not found.", 404)
    return pk


class StartupProgressView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="startups_progress", responses=dict)
    def get(self, request: Request, startup_id: str) -> Response:
        return Response(progress.for_assistant(_viewable_startup(request, startup_id)))


class StartupProgressLiveView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="startups_progress_live", responses=dict)
    def get(self, request: Request, startup_id: str) -> Response:
        expires = progress.register_interest(_viewable_startup(request, startup_id))
        return Response({"ok": True, "expires_in": expires})
