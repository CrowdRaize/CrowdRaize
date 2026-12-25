"""HTTP views for crowdraise.poc (POC-F03+)."""

from __future__ import annotations

from typing import Any, cast

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import IsActiveUser
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import GlobalUserThrottle
from crowdraise.poc import (
    access,
    chat_edits,
    checks,
    generation,
    members,
    previews,
    publishing,
    upgrades,
    versions,
    visual,
)
from crowdraise.poc.api import serializers as s


class PocVersionCursorPagination(CursorPagination):
    ordering = ("-version",)


class PocChatEditCursorPagination(CursorPagination):
    ordering = ("-created_at", "-id")


def _examples(*codes: str) -> list[OpenApiExample]:
    return [OpenApiExample(code, value=s.ERROR_EXAMPLES[code], response_only=True) for code in codes]


class StartupMembersView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="startup_members_list",
        responses={200: s.StartupMemberListResponseSerializer},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        results = members.list_members(user, startup_id)
        return Response({"results": results}, status=200)

    @extend_schema(
        operation_id="startup_members_invite",
        request=s.StartupMemberInviteRequestSerializer,
        responses={202: s.StartupMemberInviteResponseSerializer},
        examples=_examples("validation_error", "forbidden_role", "not_found", "member_limit_reached"),
    )
    def post(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        # Enforce team access (404) and owner role (403) before payload validation so non-team/editor
        # requests never probe validation rules.
        startup = members.get_startup_for_team(user, startup_id)
        if not members.is_owner(user, startup):
            from crowdraise.auth.permissions import FORBIDDEN_ROLE_MESSAGE
            from crowdraise.platform.errors import DomainError

            raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)

        body = s.StartupMemberInviteRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        result = members.invite_member(user, startup.pk, str(body.validated_data["email"]))
        return Response(result, status=202)


class StartupMemberDetailView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="startup_members_remove",
        responses={204: None},
        examples=_examples("forbidden_role", "not_found", "cannot_remove_owner"),
    )
    def delete(self, request: Request, startup_id: str, user_id: str) -> Response:
        user = cast("User", request.user)
        members.remove_member(user, startup_id, user_id)
        return Response(status=204)


class StartupPocView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="startup_poc_retrieve",
        responses={200: s.StartupPocResponseSerializer},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        poc_data = generation.get_startup_poc(user, startup_id)
        return Response({"poc": poc_data}, status=200)

    @extend_schema(
        operation_id="startup_poc_generate",
        request=None,
        responses={202: s.PocGenerateJobResponseSerializer},
        examples=_examples("not_found", "context_missing", "generation_in_progress", "poc_taken_down"),
    )
    def post(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        job = generation.start_generation(user, startup_id)
        return Response({"job_id": str(job.pk)}, status=202)


class PocVersionListView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_versions_list",
        parameters=[
            OpenApiParameter("cursor", str, required=False, description="Opaque pagination cursor."),
            OpenApiParameter("limit", int, required=False, description="Page size (1-100, default 20)."),
        ],
        responses={200: s.PocVersionSummarySerializer(many=True)},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        paginator = PocVersionCursorPagination()
        page = paginator.paginate_queryset(versions.list_queryset(poc), request, view=self)
        data = [versions.serialize_version_summary(v, poc=poc) for v in (page or [])]
        return paginator.get_paginated_response(data)


class PocVersionDetailView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_versions_detail",
        responses={200: s.PocVersionDetailSerializer},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, poc_id: str, v: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        try:
            ver_num = int(v)
        except ValueError:
            raise DomainError("not_found", "Not found.", 404) from None
        ver = versions.get(poc, ver_num)
        return Response(versions.serialize_version_detail(ver, poc=poc), status=200)


class PocUndoView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_undo",
        request=s.PocUndoRequestSerializer,
        responses={201: s.PocVersionDetailSerializer},
        examples=_examples("not_found", "nothing_to_undo", "stale_base_version", "poc_purged"),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        raw_data: dict[str, Any] = request.data if isinstance(request.data, dict) else {}
        body = s.PocUndoRequestSerializer(data=raw_data)
        body.is_valid(raise_exception=True)
        base_ver = body.validated_data.get("base_version")
        new_ver = versions.undo(poc, user, base_version=base_ver)
        return Response(versions.serialize_version_detail(new_ver, poc=poc), status=201)


class PocPreviewLinkView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_preview_link_create",
        request=s.PocPreviewLinkRequestSerializer,
        responses={200: s.PocPreviewLinkResponseSerializer},
        examples=_examples("validation_error", "not_found"),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        # Check team access first so outsiders always receive 404 before body validation.
        access.get_poc_for_team(user, poc_id)
        body = s.PocPreviewLinkRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        result = previews.create_preview_link(
            user,
            poc_id,
            version=body.validated_data.get("version"),
            preview_id=body.validated_data.get("preview_id"),
        )
        return Response(result, status=200)


class PocVisualEditView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_visual_edit",
        request=s.PocVisualEditRequestSerializer,
        responses={201: s.PocVersionDetailSerializer},
        examples=_examples(
            "validation_error",
            "not_found",
            "path_not_allowed",
            "patch_invalid",
            "poc_spec_invalid",
            "stale_base_version",
            "poc_not_editable",
        ),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        body = s.PocVisualEditRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        new_ver = visual.apply(
            poc,
            user,
            body.validated_data["patch"],
            int(body.validated_data["base_version"]),
        )
        return Response(versions.serialize_version_detail(new_ver, poc=poc), status=201)


class PocChatEditView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_chat_edits_list",
        parameters=[
            OpenApiParameter("status", str, required=False, description="Filter by status (e.g. previewed)."),
            OpenApiParameter("cursor", str, required=False, description="Opaque pagination cursor."),
            OpenApiParameter("limit", int, required=False, description="Page size (1-100, default 20)."),
        ],
        responses={200: s.PocChatEditSummarySerializer(many=True)},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        status_filter = request.query_params.get("status")
        paginator = PocChatEditCursorPagination()
        page = paginator.paginate_queryset(chat_edits.list_queryset(poc, status=status_filter), request, view=self)
        data = [
            {
                "id": str(row.id),
                "instruction": row.instruction,
                "summary": row.summary,
                "expires_at": row.expires_at.isoformat(),
                "status": row.status,
            }
            for row in (page or [])
        ]
        return paginator.get_paginated_response(data)

    @extend_schema(
        operation_id="poc_chat_edit_create",
        request=s.PocChatEditRequestSerializer,
        responses={201: s.PocChatEditPreviewResponseSerializer},
        examples=_examples(
            "validation_error",
            "not_found",
            "stale_base_version",
            "poc_not_editable",
            "chat_patch_invalid",
            "chat_request_declined",
            "ai_paused",
            "poc_quota_exceeded",
        ),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        body = s.PocChatEditRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        result = chat_edits.create_preview(
            poc,
            user,
            str(body.validated_data["instruction"]),
            int(body.validated_data["base_version"]),
        )
        return Response(result, status=201)


class PocChatEditAcceptView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_chat_edit_accept",
        request=None,
        responses={201: s.PocVersionDetailSerializer},
        examples=_examples(
            "not_found",
            "preview_not_pending",
            "preview_expired",
            "stale_base_version",
            "poc_not_editable",
        ),
    )
    def post(self, request: Request, poc_id: str, preview_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        new_ver = chat_edits.accept_preview(poc, user, preview_id)
        return Response(versions.serialize_version_detail(new_ver, poc=poc), status=201)


class PocChatEditRejectView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_chat_edit_reject",
        request=None,
        responses={200: s.PocChatEditRejectResponseSerializer},
        examples=_examples("not_found", "preview_not_pending"),
    )
    def post(self, request: Request, poc_id: str, preview_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        result = chat_edits.reject_preview(poc, user, preview_id)
        return Response(result, status=200)


class PocVersionPublishView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_version_publish",
        request=s.PocPublishRequestSerializer,
        responses={200: s.PocPublishResponseSerializer},
        examples=_examples(
            "not_found",
            "forbidden_role",
            "poc_taken_down",
            "poc_not_publishable",
            "asset_unavailable",
            "poc_check_failed",
            "soft_failures_unacknowledged",
        ),
    )
    def post(self, request: Request, poc_id: str, v: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        try:
            ver_num = int(v)
        except ValueError:
            raise DomainError("not_found", "Not found.", 404) from None
        body = s.PocPublishRequestSerializer(data=request.data or {})
        body.is_valid(raise_exception=True)
        result = publishing.publish(
            poc,
            user,
            ver_num,
            acknowledge_soft_failures=bool(body.validated_data.get("acknowledge_soft_failures", False)),
        )
        return Response(result, status=200)


class PocLiveView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_unpublish",
        responses={200: s.PocUnpublishResponseSerializer},
        examples=_examples("not_found", "forbidden_role", "not_live"),
    )
    def delete(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        result = publishing.unpublish(poc, user)
        return Response(result, status=200)


class PocRestoreView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_restore",
        request=None,
        responses={200: s.PocSiteDetailSerializer},
        examples=_examples("not_found", "forbidden_role", "not_expired", "poc_purged", "poc_taken_down"),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        result = publishing.restore(poc, user)
        return Response(result, status=200)


class PocUpgradeView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_upgrade_detail",
        responses={200: s.PocUpgradeDetailSerializer},
        examples=_examples("not_found", "forbidden_role", "feature_disabled"),
    )
    def get(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        return Response(upgrades.get_upgrade(poc, user), status=200)

    @extend_schema(
        operation_id="poc_upgrade_request",
        request=s.PocUpgradeRequestSerializer,
        responses={201: s.PocUpgradeCreatedSerializer},
        examples=_examples(
            "not_found",
            "forbidden_role",
            "feature_disabled",
            "poc_not_upgradable",
            "upgrade_already_active",
            "upgrade_quota_exceeded",
        ),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        body = s.PocUpgradeRequestSerializer(data=request.data or {})
        body.is_valid(raise_exception=True)
        result = upgrades.request_upgrade(poc, user, base_version=body.validated_data.get("base_version"))
        return Response(result, status=201)

    @extend_schema(
        operation_id="poc_upgrade_cancel",
        responses={200: s.PocUpgradeCancelResponseSerializer},
        examples=_examples("not_found", "forbidden_role", "feature_disabled"),
    )
    def delete(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        return Response(upgrades.cancel_upgrade(poc, user), status=200)


class PocUpgradeRenewView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_upgrade_renew",
        request=None,
        responses={200: s.PocUpgradeDetailSerializer},
        examples=_examples("not_found", "forbidden_role", "feature_disabled", "already_renewed"),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_owner(user, poc_id)
        return Response(upgrades.renew_upgrade(poc, user), status=200)


class PocCheckView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(
        operation_id="poc_check_get",
        parameters=[OpenApiParameter("version", int, required=False, description="Version number (default latest).")],
        responses={200: s.PocCheckResponseSerializer},
        examples=_examples("not_found"),
    )
    def get(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        raw_v = request.query_params.get("version")
        ver_num: int | None = None
        if raw_v is not None and raw_v != "":
            try:
                ver_num = int(raw_v)
            except ValueError:
                raise DomainError("validation_error", "Invalid version number.", 400) from None
        return Response(checks.get_check(poc, version_num=ver_num), status=200)

    @extend_schema(
        operation_id="poc_check_recompute",
        request=s.PocCheckRequestSerializer,
        responses={200: s.PocCheckResponseSerializer},
        examples=_examples("not_found", "validation_error"),
    )
    def post(self, request: Request, poc_id: str) -> Response:
        user = cast("User", request.user)
        poc = access.get_poc_for_team(user, poc_id)
        body = s.PocCheckRequestSerializer(data=request.data or {})
        body.is_valid(raise_exception=True)
        return Response(
            checks.recompute_check(
                poc,
                user,
                version_num=body.validated_data.get("version"),
                include_fit=bool(body.validated_data.get("include_fit", False)),
            ),
            status=200,
        )
