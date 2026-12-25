import uuid
from typing import Any

from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    PolymorphicProxySerializer,
    extend_schema,
)
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth import admins, credentials, deactivation, me, mfa, registration, sessions, social
from crowdraise.auth import login as login_service
from crowdraise.auth import serializers as s
from crowdraise.auth.authentication import JWTAuthentication
from crowdraise.auth.cookies import REFRESH_COOKIE, clear_refresh_cookie, set_refresh_cookie
from crowdraise.auth.permissions import IsActiveUser, IsAuthenticatedAnyStatus
from crowdraise.platform.errors import DomainError
from crowdraise.platform.exceptions import api_exception_handler
from crowdraise.platform.throttling import AuthIPThrottle, GlobalUserThrottle, RefreshIPThrottle


def _login_response(result: Any, client: str, **extra: Any) -> Response:
    """Tokens for a sign-in or a refresh: the refresh token goes in a cookie for web and in the body for mobile."""
    me.set_mfa_session(result.user, bool(result.mfa))
    body: dict[str, Any] = {
        "access_token": result.access_token,
        "token_type": "Bearer",
        "expires_in": result.expires_in,
        "user": s.MeSerializer(result.user).data,
        **extra,
    }
    if client == "mobile":
        body["refresh_token"] = result.refresh_token
    response = Response(body)
    if client == "web":
        set_refresh_cookie(response, result.refresh_token)
    response["Cache-Control"] = "no-store"
    return response


class PublicAuthView(APIView):
    """Reachable without a token or an active account (AUTH-F04 honours `gate_exempt`)."""

    authentication_classes: Any = ()
    permission_classes = (AllowAny,)
    throttle_classes: Any = (AuthIPThrottle, GlobalUserThrottle)
    gate_exempt = True


class RegisterView(PublicAuthView):
    @extend_schema(
        request=s.RegisterSerializer,
        responses={
            202: s.MessageSerializer,
            400: s.error_response(
                "Invalid input or weak password.",
                s.error_example(
                    "validation_error",
                    "Invalid input.",
                    {"fields": {"email": ["Enter a valid email address."]}},
                    "400",
                ),
                s.error_example(
                    "weak_password",
                    "This password is too common.",
                    {"fields": {"password": ["This password is too common."]}},
                    "400",
                ),
            ),
            429: s.RATE_LIMITED,
        },
        examples=[
            OpenApiExample(
                "founder",
                value={
                    "email": "ada@example.com",
                    "password": "correct horse battery staple",
                    "full_name": "Ada Lovelace",
                },
                request_only=True,
            ),
            OpenApiExample(
                "accepted", value={"message": registration.REGISTER_MESSAGE}, response_only=True, status_codes=["202"]
            ),
        ],
        operation_id="auth_register",
    )
    def post(self, request: Request) -> Response:
        data = s.RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        registration.register(**data.validated_data)
        return Response({"message": registration.REGISTER_MESSAGE}, status=202)


class VerifyEmailView(PublicAuthView):
    @extend_schema(
        request=s.VerifyEmailSerializer,
        responses={
            200: s.VerifyEmailResponseSerializer,
            400: s.error_response(
                "The link is invalid, used or expired.",
                s.error_example(
                    "token_invalid",
                    "This link is invalid or has expired.",
                    {"resend_url": "/api/v1/auth/verify-email/resend"},
                    "400",
                ),
            ),
            429: s.RATE_LIMITED,
        },
        operation_id="auth_verify_email",
    )
    def post(self, request: Request) -> Response:
        data = s.VerifyEmailSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = registration.verify_email(data.validated_data["token"])
        return Response({"user": s.UserBriefSerializer(user).data})


class ResendVerificationView(PublicAuthView):
    @extend_schema(
        request=s.ResendSerializer,
        responses={
            202: s.MessageSerializer,
            400: s.error_response(
                "Invalid input.",
                s.error_example(
                    "validation_error", "Invalid input.", {"fields": {"email": ["Enter a valid email address."]}}, "400"
                ),
            ),
            429: s.RATE_LIMITED,
        },
        operation_id="auth_verify_email_resend",
    )
    def post(self, request: Request) -> Response:
        data = s.ResendSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        registration.resend_verification(data.validated_data["email"])
        return Response({"message": registration.RESEND_MESSAGE}, status=202)


class LoginView(PublicAuthView):
    @extend_schema(
        request=s.LoginSerializer,
        parameters=[
            OpenApiParameter("X-Client", str, OpenApiParameter.HEADER, required=True, enum=list(login_service.CLIENTS))
        ],
        responses={
            200: PolymorphicProxySerializer(
                component_name="LoginResult",
                serializers=[s.LoginResponseSerializer, s.MfaRequiredSerializer],
                resource_type_field_name=None,
            ),
            400: s.error_response(
                "Invalid input or a missing `X-Client` header.",
                s.error_example(
                    "validation_error",
                    "Invalid input.",
                    {"fields": {"x_client": ["Send the X-Client header with the value web or mobile."]}},
                    "400",
                ),
            ),
            401: s.error_response(
                "Wrong email or password (the same answer for an unknown email).",
                s.error_example("invalid_credentials", "Email or password is incorrect.", {}, "401"),
            ),
            403: s.error_response(
                "Email not verified, account suspended, or an admin signing in from the mobile app.",
                s.error_example("admin_web_only", mfa.web_only().message, {}, "403"),
                s.error_example(
                    "email_unverified",
                    "Verify your email address to sign in.",
                    {"resend_url": login_service.RESEND_URL},
                    "403",
                ),
                s.error_example("account_suspended", "This account is suspended. Contact support.", {}, "403"),
            ),
            423: s.error_response(
                "Too many wrong passwords (or, for an admin, wrong authenticator codes); the account is locked.",
                s.error_example(
                    "account_locked", "Too many attempts. Try again in 15 minutes.", {"retry_after_s": 900}, "423"
                ),
            ),
            429: s.RATE_LIMITED,
        },
        examples=[
            OpenApiExample(
                "mfa_required",
                value={"mfa_required": True, "mfa_token": "x9K2vQ...", "expires_in": 300},
                response_only=True,
                status_codes=["200"],
            ),
            OpenApiExample(
                "credentials",
                value={"email": "ada@example.com", "password": "correct horse battery staple"},
                request_only=True,
            ),
            OpenApiExample(
                "signed in (web)",
                value={
                    "access_token": "eyJhbGciOiJIUzI1NiIs...",
                    "token_type": "Bearer",
                    "expires_in": 900,
                    "user": {
                        "id": "8f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
                        "email": "ada@example.com",
                        "full_name": "Ada Lovelace",
                        "role": "founder",
                        "status": "pending_onboarding",
                        "country": None,
                        "email_verified_at": "2026-12-02T10:00:00Z",
                    },
                },
                response_only=True,
                status_codes=["200"],
            ),
        ],
        operation_id="auth_login",
    )
    def post(self, request: Request) -> Response:
        data = s.LoginSerializer(data=request.data)
        client = request.headers.get("X-Client", "")
        errors: dict[str, Any] = {} if data.is_valid() else dict(data.errors)
        if client not in login_service.CLIENTS:
            errors["x_client"] = ["Send the X-Client header with the value web or mobile."]
        if errors:
            raise ValidationError(errors)
        result = login_service.login(
            data.validated_data["email"], data.validated_data["password"], client=client, request=request
        )
        if isinstance(result, login_service.MfaChallenge):
            response = Response({"mfa_required": True, "mfa_token": result.mfa_token, "expires_in": result.expires_in})
            response["Cache-Control"] = "no-store"
            return response
        return _login_response(result, client)


CLIENT_ERROR = "Send the X-Client header with the value web or mobile."
CLIENT_PARAM = OpenApiParameter(
    "X-Client", str, OpenApiParameter.HEADER, required=True, enum=list(login_service.CLIENTS)
)
INVALID_REFRESH = s.error_response(
    "The refresh token is unknown, expired, or its session ended.",
    s.error_example("invalid_refresh_token", sessions.INVALID_MESSAGE, {}, "401"),
    s.error_example("refresh_reuse_detected", sessions.REUSE_MESSAGE, {}, "401"),
)


def _client(request: Request) -> str:
    client = request.headers.get("X-Client", "")
    if client not in login_service.CLIENTS:
        raise ValidationError({"x_client": [CLIENT_ERROR]})
    return client


def _presented_token(request: Request, client: str) -> str:
    """Web sends the cookie, mobile the body field. A missing token is simply an invalid one."""
    if client == "web":
        return str(request.COOKIES.get(REFRESH_COOKIE, ""))
    value = request.data.get("refresh_token", "") if isinstance(request.data, dict) else ""
    return value if isinstance(value, str) else ""


class AuthenticatedAuthView(APIView):
    """Needs a valid access token; usable by any signed-in status (AUTH-F04 honours `gate_exempt`)."""

    authentication_classes = (JWTAuthentication,)
    permission_classes: tuple[type[BasePermission], ...] = (IsAuthenticatedAnyStatus,)
    throttle_classes = (GlobalUserThrottle,)
    gate_exempt = True


class RefreshView(PublicAuthView):
    throttle_classes = (RefreshIPThrottle, GlobalUserThrottle)

    @extend_schema(
        request=s.RefreshRequestSerializer,
        parameters=[CLIENT_PARAM],
        responses={
            200: s.LoginResponseSerializer,
            400: s.error_response(
                "A missing `X-Client` header.",
                s.error_example("validation_error", "Invalid input.", {"fields": {"x_client": [CLIENT_ERROR]}}, "400"),
            ),
            401: INVALID_REFRESH,
            429: s.RATE_LIMITED,
        },
        operation_id="auth_token_refresh",
    )
    def post(self, request: Request) -> Response:
        client = _client(request)
        try:
            result = sessions.rotate(_presented_token(request, client), request, client)
        except DomainError as exc:
            response = api_exception_handler(exc, {})
            if client == "web":
                clear_refresh_cookie(response)
            return response
        return _login_response(result, client)


class LogoutView(PublicAuthView):
    @extend_schema(
        request=s.RefreshRequestSerializer,
        parameters=[CLIENT_PARAM],
        responses={
            204: OpenApiResponse(description="Signed out (also when the token was unknown)."),
            429: s.RATE_LIMITED,
        },
        operation_id="auth_logout",
    )
    def post(self, request: Request) -> Response:
        client = _client(request)
        raw = _presented_token(request, client)
        if raw:
            sessions.logout(raw)
        response = Response(status=204)
        if client == "web":
            clear_refresh_cookie(response)
        return response


class LogoutAllView(AuthenticatedAuthView):
    @extend_schema(
        request=None,
        parameters=[CLIENT_PARAM],
        responses={204: OpenApiResponse(description="Every session of the user ended.")},
        operation_id="auth_logout_all",
    )
    def post(self, request: Request) -> Response:
        client = request.headers.get("X-Client", "")
        sessions.revoke_all(request.user, "logout_all")  # type: ignore[arg-type]
        response = Response(status=204)
        if client == "web":
            clear_refresh_cookie(response)
        return response


class SessionListView(AuthenticatedAuthView):
    @extend_schema(responses={200: s.SessionListSerializer}, operation_id="auth_sessions_list")
    def get(self, request: Request) -> Response:
        current = str(request.auth["fam"]) if isinstance(request.auth, dict) else ""
        results = [
            {**item, "current": str(item["id"]) == current}
            for item in sessions.list_sessions(request.user)  # type: ignore[arg-type]
        ]
        return Response({"results": results, "next_cursor": None})


class SessionDetailView(AuthenticatedAuthView):
    @extend_schema(
        responses={
            204: OpenApiResponse(description="The session was ended."),
            404: s.error_response(
                "Unknown session, or one of another user.",
                s.error_example("not_found", "Session not found.", {}, "404"),
            ),
        },
        operation_id="auth_sessions_delete",
    )
    def delete(self, request: Request, family_id: uuid.UUID) -> Response:
        sessions.revoke_session(request.user, family_id)  # type: ignore[arg-type]
        return Response(status=204)


class MeView(APIView):
    """Who the signed-in user is and what they must do next. Open to every status (the access gate allows /auth/)."""

    authentication_classes = (JWTAuthentication,)
    permission_classes = (IsActiveUser,)
    gate_exempt = True

    @extend_schema(
        responses={
            200: s.MeSerializer,
            401: s.error_response(
                "No valid access token.", s.error_example("unauthenticated", "Sign in again.", {}, "401")
            ),
        },
        operation_id="auth_me",
    )
    def get(self, request: Request) -> Response:
        user = request.user
        if isinstance(user, User) and user.role == Role.ADMIN:  # one extra query: did this session pass the 2nd factor
            claims = request.auth if isinstance(request.auth, dict) else {}
            me.set_mfa_session(user, sessions.family_has_mfa(uuid.UUID(str(claims["fam"]))))
        return Response(s.MeSerializer(user).data)


class PasswordResetView(PublicAuthView):
    @extend_schema(
        request=s.PasswordResetSerializer,
        responses={
            202: s.MessageSerializer,
            400: s.error_response(
                "Invalid input.",
                s.error_example(
                    "validation_error", "Invalid input.", {"fields": {"email": ["Enter a valid email address."]}}, "400"
                ),
            ),
            429: s.RATE_LIMITED,
        },
        examples=[
            OpenApiExample(
                "accepted", value={"message": credentials.RESET_MESSAGE}, response_only=True, status_codes=["202"]
            )
        ],
        operation_id="auth_password_reset",
    )
    def post(self, request: Request) -> Response:
        data = s.PasswordResetSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        credentials.request_reset(data.validated_data["email"])
        return Response({"message": credentials.RESET_MESSAGE}, status=202)


class PasswordResetConfirmView(PublicAuthView):
    @extend_schema(
        request=s.PasswordResetConfirmSerializer,
        responses={
            200: s.MessageSerializer,
            400: s.error_response(
                "The link is invalid, used or expired, or the new password is weak.",
                s.error_example(
                    "token_invalid",
                    "This link is invalid or has expired.",
                    {"resend_url": "/api/v1/auth/password/reset"},
                    "400",
                ),
                s.error_example(
                    "weak_password",
                    "This password is too common.",
                    {"fields": {"new_password": ["This password is too common."]}},
                    "400",
                ),
            ),
            429: s.RATE_LIMITED,
        },
        examples=[
            OpenApiExample(
                "changed", value={"message": credentials.RESET_DONE_MESSAGE}, response_only=True, status_codes=["200"]
            )
        ],
        operation_id="auth_password_reset_confirm",
    )
    def post(self, request: Request) -> Response:
        data = s.PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        credentials.confirm_reset(data.validated_data["token"], data.validated_data["new_password"])
        return Response({"message": credentials.RESET_DONE_MESSAGE})


class PasswordChangeView(AuthenticatedAuthView):
    @extend_schema(
        request=s.PasswordChangeSerializer,
        responses={
            200: s.AccessTokenSerializer,
            400: s.error_response(
                "Wrong current password, weak or unchanged new password, or no password set.",
                s.error_example(
                    "validation_error",
                    "Invalid input.",
                    {"fields": {"current_password": [credentials.CURRENT_WRONG]}},
                    "400",
                ),
                s.error_example(
                    "weak_password",
                    "This password is too common.",
                    {"fields": {"new_password": ["This password is too common."]}},
                    "400",
                ),
                s.error_example("no_password_set", credentials.NO_PASSWORD, {}, "400"),
            ),
            423: s.error_response(
                "Too many wrong current passwords; the account is locked for a while.",
                s.error_example(
                    "account_locked", "Too many attempts. Try again in 15 minutes.", {"retry_after_s": 900}, "423"
                ),
            ),
        },
        operation_id="auth_password_change",
    )
    def post(self, request: Request) -> Response:
        data = s.PasswordChangeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = credentials.change_password(
            request.user,  # type: ignore[arg-type]
            request.auth,
            data.validated_data["current_password"],
            data.validated_data["new_password"],
        )
        response = Response(
            {"access_token": result.access_token, "token_type": "Bearer", "expires_in": result.expires_in}
        )
        response["Cache-Control"] = "no-store"
        return response


SOCIAL_ERRORS = {
    400: s.error_response(
        "Invalid input, an unverified provider email, or a provider answer that could not be trusted.",
        s.error_example(
            "social_email_unverified",
            "Your Google email isn't verified. Verify it there, or sign up with email and password.",
            {},
            "400",
        ),
        s.error_example("social_auth_failed", "We couldn't sign you in with that provider. Try again.", {}, "400"),
        s.error_example(
            "validation_error",
            "Invalid input.",
            {"fields": {"redirect_uri": ["This redirect URI is not allowed."]}},
            "400",
        ),
    ),
    403: s.error_response(
        "An admin account, or a suspended one.",
        s.error_example(
            "admin_password_only",
            "Admin accounts sign in with a password and an authenticator code.",
            {},
            "403",
        ),
        s.error_example("account_suspended", "This account is suspended. Contact support.", {}, "403"),
    ),
    404: s.error_response("Unknown provider.", s.error_example("not_found", "Not found.", {}, "404")),
    429: s.RATE_LIMITED,
    503: s.error_response(
        "The provider is unavailable.",
        s.error_example(
            "provider_unavailable",
            "Oauth google is temporarily unavailable. Please try again shortly.",
            {"provider": "oauth_google", "retry_after": 30},
            "503",
        ),
    ),
}


class SocialSignInView(PublicAuthView):
    @extend_schema(
        request=s.SocialSignInSerializer,
        parameters=[CLIENT_PARAM],
        responses={
            200: PolymorphicProxySerializer(
                component_name="SocialSignInResult",
                serializers=[s.LoginResponseSerializer, s.NeedsRoleSerializer],
                resource_type_field_name=None,
            ),
            **SOCIAL_ERRORS,
        },
        examples=[
            OpenApiExample(
                "authorization code",
                value={
                    "code": "4/0Ab...",
                    "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
                    "redirect_uri": "https://app.crowdraise.app/auth/callback/google",
                    "nonce": "n-0S6_WzA2Mj",
                },
                request_only=True,
            ),
            OpenApiExample(
                "new user needs a role",
                value={
                    "needs_role": True,
                    "signup_token": "eyJhbGciOiJIUzI1NiIs...",
                    "email": "grace@example.com",
                    "full_name": "Grace Hopper",
                },
                response_only=True,
                status_codes=["200"],
            ),
        ],
        operation_id="auth_social_sign_in",
    )
    def post(self, request: Request, provider: str) -> Response:
        client = _client(request)
        data = s.SocialSignInSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        if not social.allowed_redirect(data.validated_data["redirect_uri"]):
            raise ValidationError({"redirect_uri": ["This redirect URI is not allowed."]})
        outcome = social.social_sign_in(
            provider,
            code=data.validated_data["code"],
            code_verifier=data.validated_data["code_verifier"],
            redirect_uri=data.validated_data["redirect_uri"],
            nonce=data.validated_data.get("nonce"),
            client=client,
            request=request,
        )
        if isinstance(outcome, social.NeedsRole):
            response = Response(
                {
                    "needs_role": True,
                    "signup_token": outcome.signup_token,
                    "email": outcome.email,
                    "full_name": outcome.full_name,
                }
            )
            response["Cache-Control"] = "no-store"
            return response
        return _login_response(outcome, client)


class SocialCompleteRoleView(PublicAuthView):
    @extend_schema(
        request=s.SocialCompleteRoleSerializer,
        parameters=[CLIENT_PARAM],
        responses={
            200: s.LoginResponseSerializer,
            400: s.error_response(
                "Invalid input, or the sign-up link is invalid, used or expired.",
                s.error_example(
                    "token_invalid",
                    "This sign-up link is invalid or has expired. Start again.",
                    {"resend_url": None},
                    "400",
                ),
            ),
            403: SOCIAL_ERRORS[403],
            429: s.RATE_LIMITED,
        },
        operation_id="auth_social_complete_role",
    )
    def post(self, request: Request) -> Response:
        client = _client(request)
        data = s.SocialCompleteRoleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = social.complete_role(
            signup_token=data.validated_data["signup_token"],
            role=Role.UNASSIGNED,
            full_name=data.validated_data.get("full_name"),
            client=client,
            request=request,
        )
        return _login_response(result, client)


class DeactivateView(AuthenticatedAuthView):
    @extend_schema(
        request=s.DeactivateSerializer,
        parameters=[CLIENT_PARAM],
        responses={
            200: s.MessageSerializer,
            400: s.error_response(
                "Wrong password, or the confirmation word is missing.",
                s.error_example(
                    "validation_error", "Invalid input.", {"fields": {"password": ["Incorrect password."]}}, "400"
                ),
            ),
            403: s.error_response(
                "A social-only account needs a fresh sign-in, or an admin tried it.",
                s.error_example("reauth_required", "Sign in again, then deactivate.", {}, "403"),
                s.error_example("forbidden_role", "Your account type can't do this.", {}, "403"),
            ),
            409: s.error_response(
                "Another part of the product blocks deactivation for now.",
                s.error_example(
                    "deactivation_blocked",
                    "This account can't be deactivated yet.",
                    {"reason": "open_held_payment"},
                    "409",
                ),
            ),
            423: s.error_response(
                "Too many wrong passwords.",
                s.error_example(
                    "account_locked", "Too many attempts. Try again in 15 minutes.", {"retry_after_s": 900}, "423"
                ),
            ),
        },
        operation_id="auth_deactivate",
    )
    def post(self, request: Request) -> Response:
        data = s.DeactivateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        deactivation.deactivate(
            request.user,  # type: ignore[arg-type]
            request.auth,
            password=data.validated_data.get("password"),
            confirm=data.validated_data.get("confirm"),
        )
        response = Response({"message": deactivation.DEACTIVATED_MESSAGE})
        if request.headers.get("X-Client", "") == "web":
            clear_refresh_cookie(response)
        return response


class AcceptAdminInviteView(PublicAuthView):
    @extend_schema(
        request=s.AcceptInviteSerializer,
        responses={
            200: s.MessageSerializer,
            400: s.error_response(
                "The link is invalid, used or expired, or the password is weak.",
                s.error_example("token_invalid", "This link is invalid or has expired.", {}, "400"),
                s.error_example(
                    "weak_password",
                    "This password is too common.",
                    {"fields": {"password": ["This password is too common."]}},
                    "400",
                ),
            ),
            429: s.RATE_LIMITED,
        },
        operation_id="auth_admin_invite_accept",
    )
    def post(self, request: Request) -> Response:
        data = s.AcceptInviteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        admins.accept_invite(data.validated_data["token"], data.validated_data["password"])
        return Response({"message": admins.ACCEPTED_MESSAGE})
