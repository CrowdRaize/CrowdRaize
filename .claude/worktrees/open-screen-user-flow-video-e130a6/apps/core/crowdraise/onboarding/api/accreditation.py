"""Accreditation endpoints and the provider webhook (ONBD-F13)."""

import time
from typing import Any, cast

import structlog
from drf_spectacular.utils import OpenApiExample
from rest_framework import serializers
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.onboarding.accreditation import METHODS, WEBHOOK_TOLERANCE_SECONDS, WebhookSignatureError, service
from crowdraise.onboarding.api.docs import schema
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.throttling import WebhookIPThrottle

logger = structlog.get_logger(__name__)


class StartSerializer(serializers.Serializer[Any]):
    method = serializers.ChoiceField(choices=METHODS)


class StartedSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    status = serializers.CharField()
    method = serializers.CharField()
    redirect_url = serializers.CharField()
    started_at = serializers.DateTimeField()


class StatusSerializer(serializers.Serializer[Any]):
    status = serializers.ChoiceField(choices=["none", "pending", "verified", "rejected", "expired"])
    method = serializers.CharField(allow_null=True)
    started_at = serializers.DateTimeField(allow_null=True)
    verified_at = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    reason = serializers.CharField(allow_blank=True)
    redirect_url = serializers.CharField(allow_null=True)
    renewable = serializers.BooleanField()
    days_left = serializers.IntegerField(allow_null=True)
    methods = serializers.ListField(child=serializers.CharField())


def _example(code: str, message: str, details: dict[str, Any], status: str) -> OpenApiExample:
    return OpenApiExample(
        code,
        value={"error": {"code": code, "message": message, "details": details}},
        response_only=True,
        status_codes=[status],
    )


ERRORS = [
    _example("accreditation_pending", "Your verification is still in progress.", {}, "409"),
    _example("accreditation_current", "Your verification is still valid.", {"days_left": 60}, "409"),
    _example(
        "accreditation_required",
        "You need a current accredited-investor verification to sign or fund.",
        {"status": "none", "expires_at": None},
        "403",
    ),
]


class AccreditationView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @schema(responses=StatusSerializer, operation_id="onboarding_accreditation_get")
    def get(self, request: Request) -> Response:
        return Response(service.status_view(cast("User", request.user)))

    @schema(
        request=StartSerializer,
        responses={201: StartedSerializer},
        examples=ERRORS,
        operation_id="onboarding_accreditation_start",
    )
    @idempotent(required=True)
    def post(self, request: Request) -> Response:
        body = StartSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        check = service.start(cast("User", request.user), body.validated_data["method"])
        return Response(
            {
                "id": str(check.pk),
                "status": check.status,
                "method": check.method,
                "redirect_url": check.redirect_url,
                "started_at": check.started_at,
            },
            status=201,
        )


class AccreditationWebhookView(APIView):
    """Public: the provider's signed result. Signature and a 5-minute window are checked before anything is read."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [WebhookIPThrottle]
    gate_exempt = True

    @schema(
        request=None,
        responses={200: dict},
        examples=[
            _example("invalid_signature", "The signature is not valid.", {}, "401"),
            _example("stale_webhook", "The timestamp is too old or too new.", {}, "400"),
        ],
        operation_id="webhooks_accreditation",
    )
    def post(self, request: Request) -> Response:
        payload = request.body
        signature = request.headers.get("X-Signature", "")
        timestamp = request.headers.get("X-Timestamp", "")
        try:
            event = providers.get(service.PROVIDER).verify_webhook(
                payload=payload, signature=signature, timestamp=timestamp
            )
        except WebhookSignatureError:
            raise DomainError("invalid_signature", "The signature is not valid.", 401) from None
        try:
            fresh = abs(time.time() - int(timestamp)) <= WEBHOOK_TOLERANCE_SECONDS
        except ValueError:
            fresh = False
        if not fresh:
            raise DomainError("stale_webhook", "The timestamp is too old or too new.", 400)
        outcome = service.apply_webhook(event)
        logger.info("accreditation.webhook", outcome=outcome, provider_ref=event.provider_ref)
        return Response({"received": True})
