import logging
from typing import Any, cast

from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise import payments
from crowdraise.accounts.models import Role, User
from crowdraise.auth.serializers import error_example, error_response
from crowdraise.payments import webhooks
from crowdraise.payments.api import serializers as s
from crowdraise.payments.fake import not_found, payment_request_from
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError
from crowdraise.platform.throttling import PaymentWebhookIPThrottle

logger = logging.getLogger(__name__)

MAX_WEBHOOK_BYTES = 256 * 1024


class PaymentWebhookView(APIView):
    """Called by the payment provider, not by the web app (FUND-F05). Signature and the 5-minute window are checked
    before anything is stored; each provider event id is applied once."""

    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [PaymentWebhookIPThrottle]
    gate_exempt = True

    @extend_schema(
        operation_id="webhooks_payments",
        summary="Payment provider webhook",
        description=(
            "Called by the payment provider, not by the web app. Body: the provider's signed event envelope; header "
            "`CR-Signature: t=<unix>,v1=<hex HMAC-SHA256>`. Answers 200 for every verified event (`duplicate` when "
            "the event id was seen before); 500 makes the provider retry."
        ),
        request=None,
        responses={
            200: s.WebhookResultSerializer,
            400: error_response(
                "Bad signature, stale timestamp or not an event.",
                error_example("invalid_signature", "The signature is not valid.", {}, "400"),
                error_example("stale_webhook", "The timestamp is too old or too new.", {}, "400"),
            ),
            413: error_response(
                "Body over 256 KB.",
                error_example("payload_too_large", "The webhook body is too large.", {"max_bytes": 262144}, "413"),
            ),
            500: OpenApiResponse(description="Processing failed and was rolled back; the provider retries."),
        },
        examples=[
            OpenApiExample("processed", value={"status": "processed", "result": "applied"}, response_only=True),
            OpenApiExample("duplicate", value={"status": "duplicate"}, response_only=True),
        ],
        auth=[],
    )
    def post(self, request: Request) -> Response:
        body = request.body
        if len(body) > MAX_WEBHOOK_BYTES:
            raise DomainError(
                "payload_too_large", "The webhook body is too large.", 413, {"max_bytes": MAX_WEBHOOK_BYTES}
            )
        event = payments.provider().verify_webhook(payload=body, headers=request.headers)
        try:
            status, result = webhooks.process(event, body)
        except Exception:
            logger.exception("payments.webhook.failed", extra={"provider_event_id": event.id, "type": event.type})
            return Response(
                {"error": {"code": "internal_error", "message": "Something went wrong. Try again.", "details": {}}},
                status=500,
            )
        return Response({"status": status} if result is None else {"status": status, "result": result})


_SIMULATE = {
    "processing": fake_payments.simulate_processing,
    "success": fake_payments.simulate_success,
    "failure": fake_payments.simulate_failure,
    "ach_return": fake_payments.simulate_ach_return,
}


class FakePaymentSimulateView(APIView):
    """Dev only (OQ-FE-22): play the payer's side of a fake payment request. Registered only in fake mode outside
    production. Admins, or the investor named in the request's `metadata["investor_id"]`; anyone else gets 404."""

    @extend_schema(
        operation_id="dev_fake_payments_simulate",
        request=s.SimulateSerializer,
        responses={200: s.SimulateResultSerializer},
        extensions={"x-internal": "dev only"},
        examples=[
            OpenApiExample(
                "not_found",
                value={"error": {"code": "not_found", "message": "No such payment request.", "details": {}}},
                response_only=True,
                status_codes=["404"],
            ),
            OpenApiExample(
                "invalid_payment_state",
                value={
                    "error": {
                        "code": "invalid_payment_state",
                        "message": "A failed payment request cannot become succeeded.",
                        "details": {"status": "failed", "to": "succeeded"},
                    }
                },
                response_only=True,
                status_codes=["409"],
            ),
        ],
    )
    def post(self, request: Request, payment_request_id: str) -> Response:
        user = cast("User", request.user)
        doc = fake_payments.payment_request(payment_request_id)
        if user.role != Role.ADMIN and doc["metadata"].get("investor_id") != str(user.pk):
            raise not_found("payment request", payment_request_id)
        body = s.SimulateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        _SIMULATE[body.validated_data["outcome"]](payment_request_id)
        status = payment_request_from(fake_payments.payment_request(payment_request_id)).status
        return Response({"payment_request_id": payment_request_id, "status": status})
