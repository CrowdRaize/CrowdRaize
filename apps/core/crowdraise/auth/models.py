import uuid
from typing import ClassVar

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models

from crowdraise.accounts.fields import CIEmailField
from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel


class EmailToken(BaseModel):
    """A single-use link token. Only the SHA-256 of the raw token is stored (A-34)."""

    class Purpose(models.TextChoices):
        VERIFY_EMAIL = "verify_email", "Verify email"
        RESET_PASSWORD = "reset_password", "Reset password"  # noqa: S105 - a label, not a secret
        ADMIN_INVITE = "admin_invite", "Admin invitation"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_tokens")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "purpose"], name="crowdauth_et_user_purpose")
        ]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(purpose__in=["verify_email", "reset_password", "admin_invite"]),
                name="crowdauth_emailtoken_purpose_valid",
            )
        ]

    def __str__(self) -> str:
        return f"{self.purpose}:{self.pk}"


class RefreshToken(BaseModel):
    """One refresh token of a session. Rotation links tokens through `replaced_by`; all tokens of one login share
    `family_id`. Only the SHA-256 of the raw token is stored (A-34)."""

    class RevokedReason(models.TextChoices):
        ROTATED = "rotated", "Rotated"
        LOGOUT = "logout", "Logout"
        LOGOUT_ALL = "logout_all", "Logout everywhere"
        REUSE_DETECTED = "reuse_detected", "Reuse detected"
        PASSWORD_CHANGED = "password_changed", "Password changed"  # noqa: S105 - a label, not a secret
        STATUS_CHANGED = "status_changed", "Account status changed"
        SESSION_REVOKED = "session_revoked", "Session revoked"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="refresh_tokens")
    family_id = models.UUIDField(db_index=True)
    jti = models.UUIDField(unique=True, default=uuid.uuid4)
    token_hash = models.CharField(max_length=64, unique=True)
    user_agent = models.CharField(max_length=300, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    mfa = models.BooleanField(default=False)  # an admin session that passed the second factor (AUTH-F11)
    family_started_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=40, blank=True, choices=RevokedReason.choices)
    replaced_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="replaces")

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "revoked_at"], name="crowdauth_rt_user_revoked")
        ]

    def __str__(self) -> str:
        return f"{self.family_id}:{self.pk}"


class SocialAccount(BaseModel):
    """A Google or LinkedIn identity linked to a user (AUTH-F06). `subject` is the provider's stable `sub`."""

    class Provider(models.TextChoices):
        GOOGLE = "google", "Google"
        LINKEDIN = "linkedin", "LinkedIn"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="social_accounts")
    provider = models.CharField(max_length=20, choices=Provider.choices)
    subject = models.CharField(max_length=255)
    email = CIEmailField()  # the provider's email when the link was made
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["provider", "subject"], name="crowdauth_social_provider_subject"),
            models.UniqueConstraint(fields=["user", "provider"], name="crowdauth_social_user_provider"),
            models.CheckConstraint(
                condition=models.Q(provider__in=["google", "linkedin"]), name="crowdauth_social_provider_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.pk}"


PERMISSION_AREAS = (
    "kyc",
    "moderation",
    "accounts",
    "disputes",
    "contracts",
    "payouts",
    "marketplace",
    "poc",
    "monitoring",
    "audit",
)


class AdminProfile(BaseModel):
    """What an admin may do (AUTH-F10) and their second-factor state (AUTH-F11). One per `role=admin` user."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="admin_profile")
    is_super_admin = models.BooleanField(default=False)
    permissions = ArrayField(models.CharField(max_length=20), default=list, blank=True)
    totp_secret = EncryptedTextField(null=True, blank=True)
    totp_confirmed_at = models.DateTimeField(null=True, blank=True)
    recovery_codes = models.JSONField(default=list, blank=True)  # Argon2 hashes of the unused codes (AUTH-F11)
    failed_2fa_count = models.PositiveSmallIntegerField(default=0)
    last_failed_2fa_at = models.DateTimeField(null=True, blank=True)
    last_totp_step = models.BigIntegerField(null=True, blank=True)  # the last accepted 30 s step, against replay
    locked_until = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="admins_created"
    )
    deactivated_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(permissions__contained_by=list(PERMISSION_AREAS)),
                name="crowdauth_adminprofile_areas_valid",
            )
        ]

    def __str__(self) -> str:
        return f"admin:{self.user_id}"


def effective_permissions(profile: AdminProfile) -> set[str]:
    """Every area for a Super Admin, the listed ones otherwise, none for a deactivated admin."""
    if profile.deactivated_at is not None:
        return set()
    return set(PERMISSION_AREAS) if profile.is_super_admin else set(profile.permissions)
