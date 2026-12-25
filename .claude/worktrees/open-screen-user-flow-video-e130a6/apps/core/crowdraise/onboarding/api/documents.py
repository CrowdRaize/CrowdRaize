"""Upload wrappers and CV import endpoints (ONBD-F04)."""

from typing import Any, cast

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from crowdraise.accounts.models import User
from crowdraise.files import services as files
from crowdraise.files.serializers import DocumentSerializer, PresignResponseSerializer
from crowdraise.onboarding import cv
from crowdraise.onboarding.api.profile import OnboardingView, profile_body
from crowdraise.platform.errors import DomainError
from crowdraise.platform.throttling import GlobalUserThrottle, UploadUserThrottle

UPLOAD_KINDS = ("cv", "id_front", "id_back", "selfie")


class OnboardingPresignSerializer(serializers.Serializer[Any]):
    kind = serializers.ChoiceField(choices=UPLOAD_KINDS)
    filename = serializers.CharField(max_length=1024)
    size = serializers.IntegerField()
    mime = serializers.CharField(max_length=127)


class DocumentsView(OnboardingView):
    def get_throttles(self) -> list[Any]:
        return [UploadUserThrottle(), GlobalUserThrottle()]

    @extend_schema(
        request=OnboardingPresignSerializer,
        responses={201: PresignResponseSerializer},
        operation_id="onboarding_presign",
    )
    def post(self, request: Request) -> Response:
        user = cast("User", request.user)
        data = OnboardingPresignSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if v["kind"] not in cv.allowed_upload_kinds(user):
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"kind": ["Engineers don't upload a CV."]}}
            )
        document, post, expires_at = files.presign_upload(user, v["kind"], v["filename"], v["size"], v["mime"])
        body = PresignResponseSerializer(
            {"document_id": document.pk, "upload_url": post["url"], "fields": post["fields"], "expires_at": expires_at}
        ).data
        return Response(body, status=201)


class DocumentCompleteView(OnboardingView):
    @extend_schema(request=None, responses=DocumentSerializer, operation_id="onboarding_document_complete")
    def post(self, request: Request, document_id: str) -> Response:
        return Response(DocumentSerializer(files.complete_upload(document_id, cast("User", request.user))).data)


class CvMapResponse(serializers.Serializer[Any]):
    cv_extraction_id = serializers.UUIDField()
    job_id = serializers.UUIDField()
    status = serializers.CharField()


class CvMapView(OnboardingView):
    @extend_schema(request=None, responses={202: CvMapResponse}, operation_id="onboarding_cv_map")
    def post(self, request: Request, document_id: str) -> Response:
        extraction, job = cv.start(cast("User", request.user), document_id)
        return Response(
            {"cv_extraction_id": str(extraction.pk), "job_id": str(job.pk), "status": "pending"}, status=202
        )


class CvDetailView(OnboardingView):
    @extend_schema(responses=dict, operation_id="onboarding_cv_get")
    def get(self, request: Request, extraction_id: str) -> Response:
        user = cast("User", request.user)
        return Response(cv.view(user, cv.get_owned(user, extraction_id)))


class ApplySerializer(serializers.Serializer[Any]):
    accepted = serializers.DictField()


class CvApplyView(OnboardingView):
    @extend_schema(request=ApplySerializer, responses=dict, operation_id="onboarding_cv_apply")
    def post(self, request: Request, extraction_id: str) -> Response:
        user = cast("User", request.user)
        body = ApplySerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(profile_body(cv.apply(user, extraction_id, body.validated_data["accepted"])))
