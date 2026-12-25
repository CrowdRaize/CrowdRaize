from typing import cast

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import IsSuperAdmin, RequiresMfa
from crowdraise.files import services
from crowdraise.files.serializers import (
    DocumentSerializer,
    DownloadSerializer,
    PresignRequestSerializer,
    PresignResponseSerializer,
)
from crowdraise.platform.throttling import GlobalUserThrottle, UploadUserThrottle


class PresignView(APIView):
    throttle_classes = (UploadUserThrottle, GlobalUserThrottle)

    @extend_schema(
        request=PresignRequestSerializer, responses={201: PresignResponseSerializer}, operation_id="files_presign"
    )
    def post(self, request: Request) -> Response:
        data = PresignRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if v["kind"] == "template_approval":
            IsSuperAdmin().has_permission(request, self)
            RequiresMfa().has_permission(request, self)
        document, post, expires_at = services.presign_upload(
            cast("User", request.user), v["kind"], v["filename"], v["size"], v["mime"]
        )
        body = PresignResponseSerializer(
            {"document_id": document.pk, "upload_url": post["url"], "fields": post["fields"], "expires_at": expires_at}
        ).data
        return Response(body, status=status.HTTP_201_CREATED)


class CompleteView(APIView):
    @extend_schema(request=None, responses=DocumentSerializer, operation_id="files_complete")
    def post(self, request: Request, document_id: str) -> Response:
        return Response(DocumentSerializer(services.complete_upload(document_id, cast("User", request.user))).data)


class DocumentView(APIView):
    @extend_schema(responses=DocumentSerializer, operation_id="files_retrieve")
    def get(self, request: Request, document_id: str) -> Response:
        return Response(DocumentSerializer(services.get_for_user(document_id, cast("User", request.user))).data)


class DownloadView(APIView):
    @extend_schema(responses=DownloadSerializer, operation_id="files_download")
    def get(self, request: Request, document_id: str) -> Response:
        user = cast("User", request.user)
        document = services.get_for_user(document_id, user)
        url, expires_at = services.presign_download(document, user)
        return Response(DownloadSerializer({"url": url, "expires_at": expires_at}).data)
