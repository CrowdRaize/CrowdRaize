from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.mobile import devices, versions
from crowdraise.mobile.api import serializers as s


class MobileConfigView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @extend_schema(
        operation_id="mobile_config",
        parameters=[s.ConfigQuerySerializer],
        responses=s.MobileConfigSerializer,
        description="Read at every start, before signing in. Says whether the app must or can be updated.",
    )
    def get(self, request: Request) -> Response:
        query = s.ConfigQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        response = Response(versions.config(**query.validated_data))
        response["Cache-Control"] = "public, max-age=60"
        return response


class DevicesView(APIView):
    """Also for users who are not active yet: they get a push when their verification is decided."""

    permission_classes = (IsAuthenticated,)

    @extend_schema(
        operation_id="mobile_device_register",
        request=s.DeviceSerializer,
        responses={200: s.DeviceIdSerializer},
        description="Call it after signing in and whenever FCM gives the app a new token. The same token again updates "
        "the device. Pushes stop when this session ends.",
    )
    def post(self, request: Request) -> Response:
        data = s.DeviceSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        device = devices.register(
            cast("User", request.user),
            UUID(str(cast("dict[str, Any]", request.auth)["fam"])),
            platform=data.validated_data["platform"],
            token=data.validated_data["fcm_token"],
            app_version=data.validated_data["app_version"],
            locale=data.validated_data.get("locale", ""),
        )
        return Response({"id": device.pk})


class DeviceView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(operation_id="mobile_device_delete", responses={204: None}, description="Safe to repeat.")
    def delete(self, request: Request, device_id: UUID) -> Response:
        if not devices.remove(cast("User", request.user), device_id):
            raise NotFound
        return Response(status=204)
