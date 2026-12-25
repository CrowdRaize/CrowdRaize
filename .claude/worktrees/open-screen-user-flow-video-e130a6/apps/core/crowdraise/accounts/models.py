"""The custom user model: fields only. Authentication, endpoints and roles behaviour belong to AUTH."""

from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models

from crowdraise.accounts.fields import CIEmailField
from crowdraise.platform.models import BaseModel


class Role(models.TextChoices):
    FOUNDER = "founder", "Founder"
    INVESTOR = "investor", "Investor"
    ENGINEER = "engineer", "Engineer"
    ADMIN = "admin", "Admin"
    # Signed up but has not yet said what they are here to do; chosen in the first onboarding question (ONBD).
    UNASSIGNED = "unassigned", "Not chosen yet"


class UserStatus(models.TextChoices):
    PENDING_EMAIL = "pending_email", "Pending email verification"
    PENDING_ONBOARDING = "pending_onboarding", "Pending onboarding"
    PENDING_VERIFICATION = "pending_verification", "Pending verification"
    ACTIVE = "active", "Active"
    REJECTED = "rejected", "Rejected"
    SUSPENDED = "suspended", "Suspended"
    DEACTIVATED = "deactivated", "Deactivated"


def normalize_email_address(email: str) -> str:
    return email.strip().lower()


class UserManager(BaseUserManager["User"]):
    use_in_migrations = True

    def create_user(self, email: str, password: str | None = None, **fields: Any) -> "User":
        if not email:
            raise ValueError("An email address is required.")
        if not fields.get("role"):
            raise ValueError("A role is required.")
        user = self.model(email=normalize_email_address(email), **fields)
        user.set_password(password)  # None stores an unusable password
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **fields: Any) -> "User":
        """Django-admin superuser; used only by tests and seed data (PLAT-F19)."""
        fields.setdefault("role", Role.ADMIN)
        fields.setdefault("status", UserStatus.ACTIVE)
        fields.setdefault("is_staff", True)
        fields.setdefault("is_superuser", True)
        return self.create_user(email, password, **fields)


class User(AbstractBaseUser, PermissionsMixin, BaseModel):
    email = CIEmailField(unique=True)
    full_name = models.CharField(max_length=200, blank=True)
    role = models.CharField(max_length=20, choices=Role.choices)
    status = models.CharField(max_length=30, choices=UserStatus.choices, default=UserStatus.PENDING_EMAIL)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    token_version = models.PositiveIntegerField(default=0)
    country = models.CharField(max_length=2, null=True, blank=True)  # ISO-3166 alpha-2, upper case
    status_before_suspension = models.CharField(max_length=30, null=True, blank=True, choices=UserStatus.choices)
    deleted_at = models.DateTimeField(null=True, blank=True)
    is_staff = models.BooleanField(default=False)  # Django admin access only; not a CrowdRaise role
    # Password-login brute-force protection (AUTH-F02). Written only by the login service.
    failed_login_count = models.PositiveSmallIntegerField(default=0)
    last_failed_login_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = ["role"]

    class Meta(BaseModel.Meta):
        db_table = "accounts_user"
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(condition=models.Q(role__in=Role.values), name="accounts_user_role_valid"),
            models.CheckConstraint(condition=models.Q(status__in=UserStatus.values), name="accounts_user_status_valid"),
            models.CheckConstraint(
                condition=models.Q(country__isnull=True) | models.Q(country__regex=r"^[A-Z]{2}$"),
                name="accounts_user_country_iso3166",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        # Normalisation only (spec: email lower case, country upper case); no business logic here.
        self.email = normalize_email_address(self.email)
        if self.country:
            self.country = self.country.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return str(self.id)
