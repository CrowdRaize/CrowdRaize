"""Identity verification submission endpoints (ONBD-F06)."""

from typing import Any, cast

from drf_spectacular.utils import OpenApiExample
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from crowdraise.accounts.models import User
from crowdraise.onboarding import verification
from crowdraise.onboarding.api.docs import schema
from crowdraise.onboarding.api.profile import OnboardingView


class SubmitSerializer(serializers.Serializer[Any]):
    id_document_type = serializers.ChoiceField(choices=verification.ID_TYPES, required=False)
    id_front = serializers.UUIDField(required=False)
    id_back = serializers.UUIDField(required=False, help_text="For a passport: the signature page")
    selfie = serializers.UUIDField(required=False)


class CaseSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    status = serializers.CharField()
    attempt = serializers.IntegerField()
    id_document_type = serializers.CharField()
    reason = serializers.CharField(allow_blank=True)
    requested_documents = serializers.ListField(child=serializers.CharField())
    submitted_at = serializers.DateTimeField()
    decided_at = serializers.DateTimeField(allow_null=True)
    pending_notice_sent = serializers.BooleanField()


def _error(code: str, message: str, details: dict[str, Any], status: str) -> OpenApiExample:
    return OpenApiExample(
        code,
        value={"error": {"code": code, "message": message, "details": details}},
        response_only=True,
        status_codes=[status],
    )


ERRORS = [
    _error("verification_already_open", "You already have a verification in progress.", {"case_id": "…"}, "409"),
    _error("already_verified", "Your identity is already verified.", {}, "409"),
    _error("onboarding_incomplete", "Finish your profile before verifying.", {"missing_steps": ["basics"]}, "409"),
    _error("document_not_ready", "A file is not ready yet.", {"fields": {"selfie": ["scan_status: pending"]}}, "400"),
]


class VerificationView(OnboardingView):
    @schema(
        request=SubmitSerializer,
        responses={201: CaseSerializer, 200: CaseSerializer},
        examples=ERRORS,
        operation_id="onboarding_verification_submit",
        description="Starts a verification case (201) or, when the case is `document_requested`, replaces the "
        "requested documents (200). The automatic checks run afterwards.",
    )
    def post(self, request: Request) -> Response:
        user = cast("User", request.user)
        body = SubmitSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        case, created = verification.submit(user, {k: str(v) for k, v in body.validated_data.items()})
        return (
            Response(verification.latest_view(user), status=201 if created else 200) if case else Response(status=500)
        )

    @schema(responses=CaseSerializer, operation_id="onboarding_verification_get")
    def get(self, request: Request) -> Response:
        return Response(verification.latest_view(cast("User", request.user)))


class VerificationContinueView(OnboardingView):
    @schema(request=None, responses={204: None}, operation_id="onboarding_verification_continue")
    def post(self, request: Request) -> Response:
        verification.continue_to_workspace(cast("User", request.user))
        return Response(status=204)
