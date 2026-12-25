"""Second-factor endpoints for admins (AUTH-F11)."""

import uuid
from typing import Any

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response

from crowdraise.auth import enrollment, login, mfa
from crowdraise.auth import serializers as s
from crowdraise.auth.permissions import IsAdmin, IsAuthenticatedAnyStatus, RequiresMfa
from crowdraise.auth.views import AuthenticatedAuthView, PublicAuthView, _login_response

WEB_ONLY_HEADER = OpenApiParameter("X-Client", str, OpenApiParameter.HEADER, required=True, enum=["web"])
CODE_ERRORS = {
    400: s.error_response(
        "The code is wrong (it counts toward the lock) or the input is invalid.",
        s.error_example("mfa_invalid_code", mfa.INVALID_CODE_MESSAGE, {"attempts_left": 3}, "400"),
    ),
    423: s.error_response(
        "Five wrong codes: the account is locked for 15 minutes.",
        s.error_example("account_locked", "Too many attempts. Try again in 15 minutes.", {"retry_after_s": 900}, "423"),
    ),
}


class LoginMfaView(PublicAuthView):
    @extend_schema(
        request=s.MfaLoginSerializer,
        parameters=[WEB_ONLY_HEADER],
        responses={
            200: s.LoginResponseSerializer,
            **CODE_ERRORS,
            401: s.error_response(
                "The sign-in challenge is unknown, used or older than five minutes.",
                s.error_example("mfa_token_invalid", "Your sign-in timed out. Start again.", {}, "401"),
            ),
            403: s.error_response(
                "Admin accounts sign in on the web only.",
                s.error_example("admin_web_only", mfa.web_only().message, {}, "403"),
            ),
            429: s.RATE_LIMITED,
        },
        examples=[
            OpenApiExample("authenticator code", value={"mfa_token": "x9K2vQ...", "code": "492039"}, request_only=True),
            OpenApiExample("recovery code", value={"mfa_token": "x9K2vQ...", "code": "k3m9-x7pq"}, request_only=True),
        ],
        operation_id="auth_login_mfa",
    )
    def post(self, request: Request) -> Response:
        data = s.MfaLoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        client = request.headers.get("X-Client", "")
        if client == "mobile":
            raise mfa.web_only()
        if client != "web":
            raise ValidationError({"x_client": ["Send the X-Client header with the value web."]})
        result = login.login_second_step(data.validated_data["mfa_token"], data.validated_data["code"], request=request)
        extra: dict[str, Any] = {}
        if result.recovery_codes_left is not None:
            extra["recovery_codes_left"] = result.recovery_codes_left
        return _login_response(result, client, **extra)


class AdminSelfView(AuthenticatedAuthView):
    """An admin acting on their own sign-in security. Any admin session works (an unenrolled one must be able to
    enrol), so there is no `RequiresMfa` here except where a view adds it."""

    permission_classes: tuple[type[BasePermission], ...] = (IsAuthenticatedAnyStatus, IsAdmin)


def _family_of(request: Request) -> uuid.UUID:
    claims = request.auth if isinstance(request.auth, dict) else {}
    return uuid.UUID(str(claims["fam"]))


class MfaEnrollView(AdminSelfView):
    @extend_schema(
        request=None,
        responses={
            200: s.MfaEnrollSerializer,
            409: s.error_response(
                "An authenticator app is already set up.",
                s.error_example(
                    "mfa_already_enrolled", "An authenticator app is already set up for this account.", {}, "409"
                ),
            ),
        },
        operation_id="auth_mfa_enroll",
    )
    def post(self, request: Request) -> Response:
        response = Response(enrollment.start(request.user))
        response["Cache-Control"] = "no-store"
        return response


class MfaEnrollConfirmView(AdminSelfView):
    @extend_schema(
        request=s.MfaCodeSerializer,
        responses={
            200: s.RecoveryCodesSerializer,
            **CODE_ERRORS,
            409: s.error_response(
                "Already enrolled, or no secret was requested yet.",
                s.error_example(
                    "mfa_already_enrolled", "An authenticator app is already set up for this account.", {}, "409"
                ),
            ),
        },
        operation_id="auth_mfa_enroll_confirm",
    )
    def post(self, request: Request) -> Response:
        data = s.MfaCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        codes = enrollment.confirm(request.user, data.validated_data["code"], _family_of(request))
        response = Response({"recovery_codes": codes})
        response["Cache-Control"] = "no-store"
        return response


class RecoveryCodesView(AdminSelfView):
    permission_classes = (IsAuthenticatedAnyStatus, IsAdmin, RequiresMfa)

    @extend_schema(
        request=None,
        responses={
            200: s.RecoveryCodesSerializer,
            403: s.error_response(
                "The session has not passed the second factor.",
                s.error_example("mfa_required", mfa.MFA_REQUIRED_MESSAGE, {}, "403"),
            ),
        },
        operation_id="auth_mfa_recovery_codes",
    )
    def post(self, request: Request) -> Response:
        response = Response({"recovery_codes": enrollment.regenerate_recovery_codes(request.user)})
        response["Cache-Control"] = "no-store"
        return response
