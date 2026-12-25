"""Admin-only endpoints (AUTH-F07 suspend/reactivate, AUTH-F10 admin management)."""

import uuid

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.auth import admins, deactivation
from crowdraise.auth import serializers as s
from crowdraise.auth.authentication import JWTAuthentication
from crowdraise.auth.permissions import ADMIN_BASE_PERMISSIONS, HasAdminPermission, IsAdmin, IsSuperAdmin
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import GlobalUserThrottle


class AdminView(APIView):
    """Base of every admin endpoint. `ADMIN_BASE_PERMISSIONS` is the one place AUTH-F11 adds the second factor to."""

    authentication_classes = (JWTAuthentication,)
    permission_classes: tuple[type[BasePermission], ...] = (*ADMIN_BASE_PERMISSIONS, IsAdmin)
    throttle_classes = (GlobalUserThrottle,)


ADMIN_STATUS_ERRORS = {
    400: s.error_response(
        "A reason is required.",
        s.error_example(
            "validation_error", "Invalid input.", {"fields": {"reason": ["This field is required."]}}, "400"
        ),
    ),
    403: s.error_response(
        "Not an admin.", s.error_example("forbidden_role", "Your account type can't do this.", {}, "403")
    ),
    404: s.error_response("Unknown user.", s.error_example("not_found", "User not found.", {}, "404")),
    409: s.error_response(
        "The move is not allowed, or the target is an admin.",
        s.error_example(
            "invalid_status_transition",
            "This account can't move from deactivated to suspended.",
            {"from": "deactivated", "to": "suspended"},
            "409",
        ),
        s.error_example(
            "cannot_suspend_admin",
            "Admin accounts are managed by a Super Admin, not through this action.",
            {},
            "409",
        ),
    ),
}


class AdminSuspendView(AdminView):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("accounts"))

    @extend_schema(
        request=s.ReasonSerializer,
        responses={200: s.AdminUserStatusSerializer, **ADMIN_STATUS_ERRORS},
        operation_id="admin_user_suspend",
    )
    def post(self, request: Request, user_id: uuid.UUID) -> Response:
        data = s.ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = deactivation.suspend(request.user, user_id, data.validated_data["reason"])  # type: ignore[arg-type]
        return Response(s.AdminUserStatusSerializer(user).data)


class AdminReactivateView(AdminView):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("accounts"))

    @extend_schema(
        request=s.ReasonSerializer,
        responses={200: s.AdminUserStatusSerializer, **ADMIN_STATUS_ERRORS},
        operation_id="admin_user_reactivate",
    )
    def post(self, request: Request, user_id: uuid.UUID) -> Response:
        data = s.ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = deactivation.reactivate(request.user, user_id, data.validated_data["reason"])  # type: ignore[arg-type]
        return Response(s.AdminUserStatusSerializer(user).data)


FORBIDDEN_EXAMPLES = s.error_response(
    "Not a Super Admin.", s.error_example("forbidden_role", "Your account type can't do this.", {}, "403")
)
ADMIN_WRITE_ERRORS = {
    400: s.error_response(
        "Invalid input, a missing reason, or an unknown permission area.",
        s.error_example(
            "validation_error", "Invalid input.", {"fields": {"permissions": ["Unknown areas: ['nope']."]}}, "400"
        ),
    ),
    403: s.error_response(
        "Not a Super Admin, or the caller changed their own account.",
        s.error_example("forbidden_role", "Your account type can't do this.", {}, "403"),
        s.error_example("cannot_modify_self", "You can't change your own admin account.", {}, "403"),
    ),
    404: s.error_response("Unknown admin.", s.error_example("not_found", "Admin not found.", {}, "404")),
    409: s.error_response(
        "The change would break a rule.",
        s.error_example("last_super_admin", "CrowdRaise needs at least one active Super Admin.", {}, "409"),
        s.error_example("email_in_use", "This email already belongs to an account.", {}, "409"),
        s.error_example("already_accepted", "This invitation was already accepted.", {}, "409"),
    ),
}


class SuperAdminView(AdminView):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, IsSuperAdmin)


class AdminListCreateView(SuperAdminView):
    @extend_schema(
        parameters=[OpenApiParameter("status", str, enum=list(admins.STATUSES), required=False)],
        responses={200: s.AdminSerializer(many=True), **{403: FORBIDDEN_EXAMPLES}},
        operation_id="admin_admins_list",
    )
    def get(self, request: Request) -> Response:
        status = request.query_params.get("status")
        if status not in (None, "", *admins.STATUSES):
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"status": [f"Use one of {', '.join(admins.STATUSES)}."]})
        paginator = CursorPagination()
        page = paginator.paginate_queryset(admins.admin_queryset(status or None), request, view=self)
        rows = [admins.describe(profile) for profile in page or []]
        return paginator.get_paginated_response(s.AdminSerializer(rows, many=True).data)

    @extend_schema(
        request=s.AdminInviteSerializer,
        responses={201: s.AdminSerializer, **ADMIN_WRITE_ERRORS},
        examples=[
            OpenApiExample(
                "invite a KYC reviewer",
                value={
                    "email": "ops@crowdraise.app",
                    "full_name": "Ops Admin",
                    "is_super_admin": False,
                    "permissions": ["kyc", "moderation"],
                    "reason": "New KYC reviewer",
                },
                request_only=True,
            )
        ],
        operation_id="admin_admins_invite",
    )
    def post(self, request: Request) -> Response:
        data = s.AdminInviteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = admins.invite(request.user, **data.validated_data)  # type: ignore[arg-type]
        return Response(s.AdminSerializer(admins.describe(profile)).data, status=201)


class AdminDetailView(SuperAdminView):
    @extend_schema(
        request=s.AdminUpdateSerializer,
        responses={200: s.AdminSerializer, **ADMIN_WRITE_ERRORS},
        operation_id="admin_admins_update",
    )
    def patch(self, request: Request, user_id: uuid.UUID) -> Response:
        data = s.AdminUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = admins.update(
            request.user,  # type: ignore[arg-type]
            user_id,
            permissions=data.validated_data.get("permissions"),
            is_super_admin=data.validated_data.get("is_super_admin"),
            reason=data.validated_data["reason"],
        )
        return Response(s.AdminSerializer(admins.describe(profile)).data)


class AdminDeactivateView(SuperAdminView):
    @extend_schema(
        request=s.ReasonSerializer,
        responses={200: s.AdminSerializer, **ADMIN_WRITE_ERRORS},
        operation_id="admin_admins_deactivate",
    )
    def post(self, request: Request, user_id: uuid.UUID) -> Response:
        data = s.ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = admins.deactivate(request.user, user_id, data.validated_data["reason"])  # type: ignore[arg-type]
        return Response(s.AdminSerializer(admins.describe(profile)).data)


class AdminResendInviteView(SuperAdminView):
    @extend_schema(
        request=s.ReasonSerializer,
        responses={200: s.AdminSerializer, **ADMIN_WRITE_ERRORS},
        operation_id="admin_admins_resend_invite",
    )
    def post(self, request: Request, user_id: uuid.UUID) -> Response:
        data = s.ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        profile = admins.resend_invite(request.user, user_id, data.validated_data["reason"])  # type: ignore[arg-type]
        return Response(s.AdminSerializer(admins.describe(profile)).data)
