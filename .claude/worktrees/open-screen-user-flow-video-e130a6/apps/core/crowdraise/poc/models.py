"""Models for the PoC Runtime & Studio module (crowdraise.poc)."""

from __future__ import annotations

import secrets
from typing import Any, ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.models import BaseModel

POC_ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
POC_ID_LENGTH = 10


def generate_poc_id() -> str:
    """Generate a unique 10-character lowercase public PoC identifier."""
    for _ in range(20):
        candidate = "".join(secrets.choice(POC_ID_ALPHABET) for _ in range(POC_ID_LENGTH))
        if not PocSite.objects.filter(poc_id=candidate).exists():
            return candidate
    raise RuntimeError("Could not allocate a unique poc_id after 20 attempts.")


class TemplateKey(models.TextChoices):
    MARKETPLACE = "marketplace", "Marketplace"
    SAAS_DASHBOARD = "saas_dashboard", "SaaS Dashboard"
    ECOMMERCE = "ecommerce", "E-Commerce"
    BOOKING = "booking", "Booking & Scheduling"
    COMMUNITY = "community", "Community & Social"
    FINTECH_WALLET = "fintech_wallet", "Fintech Wallet"
    EDTECH_COURSE = "edtech_course", "EdTech Course"
    HEALTHTECH_APPOINTMENT = "healthtech_appointment", "HealthTech Appointment"
    LOGISTICS_TRACKING = "logistics_tracking", "Logistics Tracking"
    GENERIC = "generic", "Generic Product"


class PocTemplate(BaseModel):
    """Seeded product-type starting template and required structural journeys (POC-F02).

    Sync note: template JSON files under `crowdraise/poc/templates/*.json` are plain data in the
    repository; changing a template's content requires bumping its `version`.
    """

    key = models.CharField(max_length=32, choices=TemplateKey.choices, db_index=True)
    product_type = models.CharField(max_length=80)
    default_spec = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    required_pages = models.JSONField(default=list)
    required_flows = models.JSONField(default=list)
    min_records = models.JSONField(default=dict)
    required_personas = models.JSONField(default=list)
    active = models.BooleanField(default=True, db_index=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["key", "version"], name="poc_template_unique_key_version"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["key", "active"], name="poc_template_key_active_idx"),
        ]

    def __str__(self) -> str:
        state = "active" if self.active else "inactive"
        return f"{self.key}@v{self.version} ({state})"


class StartupMemberRole(models.TextChoices):
    OWNER = "owner", "Owner"
    EDITOR = "editor", "Editor"


class StartupMember(BaseModel):
    """Startup team member granting PoC Studio access (POC-F03)."""

    startup = models.ForeignKey(
        "startups.Startup",
        on_delete=models.CASCADE,
        related_name="poc_members",
    )
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="startup_memberships",
    )
    role = models.CharField(max_length=16, choices=StartupMemberRole.choices)
    invited_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invited_startup_members",
    )

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["startup", "user"], name="poc_member_uniq_startup_user"),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "role"], name="poc_member_user_role_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.startup_id}:{self.user_id} ({self.role})"


class PocSiteStatus(models.TextChoices):
    GENERATING = "generating", "Generating"
    DRAFT = "draft", "Draft"
    LIVE = "live", "Live"
    UNPUBLISHED = "unpublished", "Unpublished"
    TAKEN_DOWN = "taken_down", "Taken Down"
    EXPIRED = "expired", "Expired"


class PocTier(models.TextChoices):
    DEFAULT = "default", "Default"
    UPGRADE = "upgrade", "Upgrade"


class EditSource(models.TextChoices):
    AI_GENERATE = "ai_generate", "AI Generate"
    CACHE_HIT = "cache_hit", "Cache Hit"
    VISUAL = "visual", "Visual Edit"
    CHAT_PATCH = "chat_patch", "AI Chat Patch"
    UNDO = "undo", "Undo"
    ROLLBACK = "rollback", "Rollback"
    UPGRADE = "upgrade", "Upgrade"


class PocSite(BaseModel):
    """One PoC demo site per startup (POC-F04)."""

    startup = models.OneToOneField(
        "startups.Startup",
        on_delete=models.CASCADE,
        related_name="poc_site",
    )
    poc_id = models.CharField(max_length=10, unique=True, db_index=True)
    template = models.CharField(max_length=32, choices=TemplateKey.choices)
    live_version = models.ForeignKey(
        "poc.PocSpecVersion",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    status = models.CharField(
        max_length=16,
        choices=PocSiteStatus.choices,
        default=PocSiteStatus.GENERATING,
        db_index=True,
    )
    previous_status = models.CharField(max_length=16, blank=True, default="")
    tier = models.CharField(
        max_length=16,
        choices=PocTier.choices,
        default=PocTier.DEFAULT,
    )
    last_viewed_at = models.DateTimeField(null=True, blank=True)
    last_edited_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    takedown_reason = models.CharField(max_length=500, blank=True, default="")
    last_generation_error = models.JSONField(null=True, blank=True)
    expiry_warned_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    purged_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    acknowledged_soft_failures_for = models.PositiveIntegerField(null=True, blank=True)
    snapshot_pending = models.BooleanField(default=False)

    @property
    def public_url(self) -> str:
        base = str(settings.POC_BASE_URL).rstrip("/")
        return f"{base}/{self.poc_id}"

    def __str__(self) -> str:
        return f"{self.poc_id} ({self.status})"


class PocSpecVersionQuerySet(models.QuerySet["PocSpecVersion"]):
    def update(self, **kwargs: Any) -> int:
        raise ValueError("PocSpecVersion rows are immutable and cannot be updated.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ValueError("PocSpecVersion rows are immutable and can only be deleted via versions.purge().")

    def _purge_delete(self) -> tuple[int, dict[str, int]]:
        return super().delete()

    def _update_check_report_only(self, report: dict[str, Any] | None) -> int:
        return super().update(check_report=report)


PocSpecVersionManager = models.Manager.from_queryset(PocSpecVersionQuerySet)


class PocSpecVersion(BaseModel):
    """Immutable PoC specification version (POC-F04, POC-F05)."""

    poc = models.ForeignKey(
        "poc.PocSite",
        on_delete=models.CASCADE,
        related_name="versions",
    )
    version = models.PositiveIntegerField()
    parent_version = models.PositiveIntegerField(null=True, blank=True)
    spec = models.JSONField()
    edit_source = models.CharField(max_length=16, choices=EditSource.choices)
    patch = models.JSONField(null=True, blank=True)
    cache_key = models.CharField(max_length=64, blank=True, default="", db_index=True)
    created_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="poc_spec_versions",
    )
    ai_model = models.CharField(max_length=80, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=80, blank=True, default="")
    ai_generated = models.BooleanField(default=False)
    check_report = models.JSONField(null=True, blank=True)

    objects = PocSpecVersionManager()

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["poc", "version"], name="poc_version_unique_poc_num"),
        ]
        ordering: ClassVar[tuple[str, ...]] = ("-version", "-created_at", "-id")

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding or PocSpecVersion._base_manager.filter(pk=self.pk).exists():
            raise ValueError("PocSpecVersion rows are immutable and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("PocSpecVersion rows are immutable and can only be deleted via versions.purge().")

    def __str__(self) -> str:
        return f"{self.poc_id}@v{self.version} ({self.edit_source})"


class ChatEditStatus(models.TextChoices):
    PREVIEWED = "previewed", "Previewed"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"
    INVALID = "invalid", "Invalid"
    EXPIRED = "expired", "Expired"


class PocChatEdit(BaseModel):
    """Patch-only AI chat edit preview and lifecycle (POC-F09)."""

    poc = models.ForeignKey(
        "poc.PocSite",
        on_delete=models.CASCADE,
        related_name="chat_edits",
    )
    base_version = models.PositiveIntegerField()
    instruction = models.CharField(max_length=1000)
    summary = models.CharField(max_length=255, blank=True, default="")
    patch = models.JSONField(default=list)
    diff = models.JSONField(default=list)
    status = models.CharField(max_length=16, choices=ChatEditStatus.choices, default=ChatEditStatus.PREVIEWED)
    charged_credit = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="poc_chat_edits",
    )
    errors = models.JSONField(null=True, blank=True)
    expires_at = models.DateTimeField()
    ai_model = models.CharField(max_length=80, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=80, blank=True, default="")
    resulting_version = models.PositiveIntegerField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["poc", "status"], name="poc_chatedit_poc_status_idx"),
        ]
        ordering: ClassVar[tuple[str, ...]] = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"{self.poc_id} chat_edit {self.id} ({self.status})"


class PocUsage(BaseModel):
    """Per-user daily generation and per-PoC monthly AI edit usage counters (POC-F11)."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="poc_usages",
    )
    poc = models.ForeignKey(
        "poc.PocSite",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="usages",
    )
    period = models.CharField(max_length=10)
    spec_generations = models.PositiveIntegerField(default=0)
    ai_edits = models.PositiveIntegerField(default=0)
    credits_spent = models.PositiveIntegerField(default=0)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user", "poc", "period"],
                nulls_distinct=False,
                name="poc_usage_unique_user_poc_period",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["poc", "period"], name="poc_usage_poc_period_idx"),
        ]

    def __str__(self) -> str:
        return f"usage({self.user_id}, {self.poc_id}, {self.period})"


class UpgradeGate(models.TextChoices):
    CREDIT = "credit", "Credit"
    ADMIN_APPROVAL = "admin_approval", "Admin approval"


class UpgradeStatus(models.TextChoices):
    REQUESTED = "requested", "Requested"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"
    BUILDING = "building", "Building"
    RUNNING = "running", "Running"
    SCALED_TO_ZERO = "scaled_to_zero", "Scaled to zero"
    EXPIRED = "expired", "Expired"
    FAILED = "failed", "Failed"


class PocUpgrade(BaseModel):
    """Custom container upgrade tier lifecycle behind UPGRADE_TIER_ENABLED (POC-F12)."""

    poc = models.ForeignKey(
        "poc.PocSite",
        on_delete=models.CASCADE,
        related_name="upgrades",
    )
    requested_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="poc_upgrades_requested",
    )
    base_version = models.PositiveIntegerField()
    gate = models.CharField(max_length=20, choices=UpgradeGate.choices)
    status = models.CharField(max_length=20, choices=UpgradeStatus.choices, default=UpgradeStatus.REQUESTED)
    container_ref = models.CharField(max_length=120, blank=True, default="")
    image_ref = models.CharField(max_length=200, blank=True, default="")
    upstream_url = models.CharField(max_length=300, blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    renewed = models.BooleanField(default=False)
    decided_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="poc_upgrades_decided",
    )
    decision_reason = models.CharField(max_length=500, blank=True, default="")
    failure = models.JSONField(null=True, blank=True)
    credit_ref = models.CharField(max_length=120, blank=True, default="")
    last_active_at = models.DateTimeField(null=True, blank=True)
    files_sha256 = models.CharField(max_length=64, blank=True, default="")

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["poc", "status"], name="poc_upgrade_poc_status_idx"),
            models.Index(fields=["requested_by", "created_at"], name="poc_upgrade_user_created_idx"),
        ]
        ordering: ClassVar[tuple[str, ...]] = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"upgrade({self.poc_id}, {self.status})"
