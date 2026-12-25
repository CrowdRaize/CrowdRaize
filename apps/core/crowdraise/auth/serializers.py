from typing import Any

from drf_spectacular.utils import OpenApiExample, OpenApiResponse
from rest_framework import serializers

from crowdraise.accounts.models import Role
from crowdraise.auth.me import extensions_for
from crowdraise.auth.next_step import resolve_next_step

REGISTRATION_ROLES = (Role.FOUNDER.value, Role.INVESTOR.value, Role.ENGINEER.value)
REQUEST_ID = "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"


class ErrorEnvelopeSerializer(serializers.Serializer[Any]):
    """Documentation twin of the `ErrorEnvelope` component that PLAT's OpenAPI hook publishes."""

    error = serializers.DictField()


def error_example(code: str, message: str, details: dict[str, Any], status: str) -> OpenApiExample:
    return OpenApiExample(
        code,
        value={"error": {"code": code, "message": message, "details": details, "request_id": REQUEST_ID}},
        response_only=True,
        status_codes=[status],
    )


def error_response(description: str, *examples: OpenApiExample) -> OpenApiResponse:
    return OpenApiResponse(response=ErrorEnvelopeSerializer, description=description, examples=list(examples))


RATE_LIMITED = error_response(
    "Too many requests.",
    error_example("rate_limited", "Too many requests.", {"retry_after": 7}, "429"),
)


class RegisterSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(trim_whitespace=False, write_only=True, style={"input_type": "password"})
    full_name = serializers.CharField(min_length=2, max_length=120)


class MessageSerializer(serializers.Serializer[Any]):
    message = serializers.CharField()


class VerifyEmailSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=200)


class ResendSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)


class UserBriefSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    role = serializers.CharField()
    status = serializers.CharField()


class VerifyEmailResponseSerializer(serializers.Serializer[Any]):
    user = UserBriefSerializer()


class LoginSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(
        trim_whitespace=False, max_length=128, write_only=True, style={"input_type": "password"}
    )


class MfaRequiredSerializer(serializers.Serializer[Any]):
    """Step 1 of an enrolled admin's sign-in: no tokens yet (AUTH-F11)."""

    mfa_required = serializers.BooleanField()
    mfa_token = serializers.CharField(help_text="Send it with the 6-digit code to `POST /auth/login/mfa`.")
    expires_in = serializers.IntegerField(help_text="Seconds the token works for (300).")


class MfaLoginSerializer(serializers.Serializer[Any]):
    mfa_token = serializers.CharField(max_length=200)
    code = serializers.CharField(max_length=20, help_text="The 6-digit authenticator code or a recovery code.")


class MfaCodeSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(max_length=20, help_text="The 6-digit code from the authenticator app.")


class MfaEnrollSerializer(serializers.Serializer[Any]):
    otpauth_uri = serializers.CharField(help_text="Render this as a QR code in the browser.")
    secret = serializers.CharField(help_text="The same secret as text, for typing into an authenticator app.")


class RecoveryCodesSerializer(serializers.Serializer[Any]):
    recovery_codes = serializers.ListField(child=serializers.CharField(), help_text="Ten codes, shown once.")


class MeSerializer(serializers.Serializer[Any]):
    """The signed-in user: `GET /auth/me`, and the `user` of login and refresh responses."""

    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    role = serializers.CharField()
    status = serializers.CharField()
    country = serializers.CharField(allow_null=True)
    email_verified_at = serializers.DateTimeField(allow_null=True)
    next_step = serializers.SerializerMethodField(help_text="What the user must do next (null when nothing).")
    has_password = serializers.SerializerMethodField(help_text="False for social-only accounts.")

    def get_next_step(self, user: Any) -> str | None:
        return resolve_next_step(user)

    def get_has_password(self, user: Any) -> bool:
        return bool(user.has_usable_password())

    def to_representation(self, instance: Any) -> Any:
        return {**super().to_representation(instance), **extensions_for(instance)}


class LoginResponseSerializer(serializers.Serializer[Any]):
    access_token = serializers.CharField()
    token_type = serializers.CharField()
    expires_in = serializers.IntegerField()
    user = MeSerializer()
    refresh_token = serializers.CharField(
        required=False, help_text="Mobile only (`X-Client: mobile`). Web receives it in the `cr_refresh` cookie."
    )
    recovery_codes_left = serializers.IntegerField(
        required=False, help_text="Admin sign-in with a recovery code: how many are left, when 2 or fewer."
    )


class RefreshRequestSerializer(serializers.Serializer[Any]):
    refresh_token = serializers.CharField(
        required=False, max_length=200, help_text="Mobile only. Web sends the `cr_refresh` cookie."
    )


class SessionSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField(help_text="The session (refresh family) id; use it with DELETE /auth/sessions/{id}.")
    user_agent = serializers.CharField()
    ip = serializers.IPAddressField(allow_null=True)
    created_at = serializers.DateTimeField()
    last_used_at = serializers.DateTimeField(allow_null=True)
    current = serializers.BooleanField()
    mfa = serializers.BooleanField()


class SessionListSerializer(serializers.Serializer[Any]):
    results = SessionSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)


class PasswordResetSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)


class PasswordResetConfirmSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(trim_whitespace=False, write_only=True, style={"input_type": "password"})


class PasswordChangeSerializer(serializers.Serializer[Any]):
    current_password = serializers.CharField(
        trim_whitespace=False, max_length=128, write_only=True, style={"input_type": "password"}
    )
    new_password = serializers.CharField(trim_whitespace=False, write_only=True, style={"input_type": "password"})


class AccessTokenSerializer(serializers.Serializer[Any]):
    access_token = serializers.CharField()
    token_type = serializers.CharField()
    expires_in = serializers.IntegerField()


class SocialSignInSerializer(serializers.Serializer[Any]):
    code = serializers.CharField(max_length=2048, write_only=True)
    code_verifier = serializers.RegexField(
        r"^[A-Za-z0-9\-._~]{43,128}$", write_only=True, help_text="The PKCE verifier: 43-128 URL-safe characters."
    )
    redirect_uri = serializers.URLField(max_length=500)
    nonce = serializers.CharField(max_length=256, required=False, allow_null=True)


class SocialCompleteRoleSerializer(serializers.Serializer[Any]):
    signup_token = serializers.CharField(max_length=4096, write_only=True)
    role = serializers.ChoiceField(choices=REGISTRATION_ROLES, required=False)  # ignored: chosen during onboarding
    full_name = serializers.CharField(min_length=2, max_length=120, required=False)


class NeedsRoleSerializer(serializers.Serializer[Any]):
    needs_role = serializers.BooleanField()
    signup_token = serializers.CharField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


class ReasonSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(max_length=1000, help_text="Why; shown to the user and kept in the audit log.")


class AdminUserStatusSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    status = serializers.CharField()
    status_before_suspension = serializers.CharField(allow_null=True)


class DeactivateSerializer(serializers.Serializer[Any]):
    password = serializers.CharField(
        required=False,
        max_length=128,
        write_only=True,
        style={"input_type": "password"},
        help_text="Required for accounts with a password.",
    )
    confirm = serializers.CharField(required=False, max_length=20, help_text='Social-only accounts send "DEACTIVATE".')


class AdminSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    is_super_admin = serializers.BooleanField()
    permissions = serializers.ListField(child=serializers.CharField())
    mfa_enrolled = serializers.BooleanField()
    status = serializers.ChoiceField(choices=["active", "invited", "deactivated"])
    created_by = serializers.UUIDField(allow_null=True)
    created_at = serializers.DateTimeField()
    deactivated_at = serializers.DateTimeField(allow_null=True)


class AdminInviteSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField(max_length=254)
    full_name = serializers.CharField(min_length=2, max_length=120)
    is_super_admin = serializers.BooleanField(default=False)
    permissions = serializers.ListField(child=serializers.CharField(max_length=20), default=list, max_length=20)
    reason = serializers.CharField(max_length=1000)


class AdminUpdateSerializer(serializers.Serializer[Any]):
    permissions = serializers.ListField(child=serializers.CharField(max_length=20), required=False, max_length=20)
    is_super_admin = serializers.BooleanField(required=False)
    reason = serializers.CharField(max_length=1000)


class AcceptInviteSerializer(serializers.Serializer[Any]):
    token = serializers.CharField(max_length=200)
    password = serializers.CharField(trim_whitespace=False, write_only=True, style={"input_type": "password"})
