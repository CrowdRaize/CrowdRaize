"""Admin verification console API (ONBD-F07). Every view needs an MFA admin session with the `kyc` permission."""

from typing import Any, cast

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiExample
from rest_framework import serializers
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.auth.permissions import ADMIN_BASE_PERMISSIONS, HasAdminPermission
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.onboarding import admin_views, kyc
from crowdraise.onboarding.api.docs import schema
from crowdraise.onboarding.models import VerificationCase
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination


class KycView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [permission() for permission in (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("kyc"))]


class DecisionSerializer(serializers.Serializer[Any]):
    decision = serializers.ChoiceField(choices=kyc.DECISIONS)
    reason = serializers.CharField(allow_blank=True, help_text="10 to 500 characters; the user may see it")
    kinds = serializers.ListField(child=serializers.ChoiceField(choices=kyc.KINDS), required=False)


def _example(code: str, message: str, details: dict[str, Any], status: str) -> OpenApiExample:
    return OpenApiExample(
        code,
        value={"error": {"code": code, "message": message, "details": details}},
        response_only=True,
        status_codes=[status],
    )


DECISION_ERRORS = [
    _example("invalid_case_state", "This case can't be decided now.", {"status": "approved"}, "409"),
    _example("conflict_of_interest", "You can't decide this case.", {}, "403"),
    _example("validation_error", "Invalid input.", {"fields": {"reason": ["Use 10 to 500 characters."]}}, "400"),
]


class QueuePagination(CursorPagination):
    def get_ordering(self, request: Request, queryset: QuerySet[Any], view: Any) -> tuple[str, ...]:
        return admin_views.ordering_for(admin_views.statuses_from(request))


class VerificationListView(KycView):
    @schema(
        operation_id="admin_verifications_list",
        parameters=[],
        responses=dict,
        description="`status` is a comma list (default `auto_passed,needs_review`). The open queue is oldest first.",
    )
    def get(self, request: Request) -> Response:
        statuses = admin_views.statuses_from(request)
        queryset = VerificationCase.objects.filter(status__in=statuses).select_related("user")
        paginator = QueuePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response([admin_views.list_item(case) for case in page or []])


class VerificationDetailView(KycView):
    @schema(operation_id="admin_verifications_get", responses=dict)
    def get(self, request: Request, case_id: str) -> Response:
        return Response(admin_views.detail(admin_views.get_case(case_id)))


class DocumentView(KycView):
    @schema(operation_id="admin_verifications_document", responses=dict)
    def get(self, request: Request, case_id: str, kind: str) -> Response:
        admin = cast("User", request.user)
        case = admin_views.get_case(case_id)
        if kind not in kyc.KINDS:
            raise DomainError("not_found", "Not found.", 404)
        if case.images_deleted_at is not None:
            raise DomainError("images_deleted", "These images were deleted after the account closed.", 410)
        document_id = case.documents.get(kind)
        document = Document.objects.filter(pk=document_id, deleted_at__isnull=True).first() if document_id else None
        if document is None:
            raise DomainError("not_found", "Not found.", 404)
        audit.record(
            actor=admin,
            action="verification.document_viewed",
            target_type="verification_case",
            target_id=case.pk,
            data={"case_id": str(case.pk), "kind": kind, "document_id": str(document.pk)},
        )
        url, expires_at = storage.presign_download(document, admin)
        return Response({"url": url, "expires_at": expires_at})


class DecisionView(KycView):
    @schema(
        request=DecisionSerializer, responses=dict, examples=DECISION_ERRORS, operation_id="admin_verifications_decide"
    )
    def post(self, request: Request, case_id: str) -> Response:
        admin = cast("User", request.user)
        body = DecisionSerializer(data=request.data)
        if not body.is_valid():
            fields = {k: v for k, v in body.errors.items() if k in ("decision", "kinds")}
            if fields:
                raise DomainError("validation_error", "Invalid input.", 400, {"fields": fields})
        data = request.data if isinstance(request.data, dict) else {}
        case = kyc.decide(
            case_id, admin=admin, decision=str(data.get("decision")), reason=data.get("reason"), kinds=data.get("kinds")
        )
        return Response(admin_views.detail(case))
