"""Base models every CrowdRaise model inherits from."""

import uuid
from typing import Any, ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone

from crowdraise.platform.errors import DomainError


class BaseModel(models.Model):
    """UUID primary key (generated in Python, so it exists before insert) and timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering: ClassVar[tuple[str, ...]] = ("-created_at", "-id")


class VersionConflict(DomainError):
    """The row was changed by someone else since it was read. Always 409 `version_conflict`."""

    def __init__(self, current_version: int | None) -> None:
        super().__init__(
            "version_conflict",
            "This record was changed by someone else. Reload and try again.",
            409,
            {"current_version": current_version},
        )
        self.current_version = current_version


class VersionedModel(BaseModel):
    """Optimistic concurrency: every write states the version it read and increments it atomically."""

    version = models.PositiveIntegerField(default=1)

    class Meta(BaseModel.Meta):
        abstract = True

    def save_with_version(self, expected_version: int, update_fields: list[str] | None = None) -> None:
        """Write this instance with a single conditional UPDATE:
        `UPDATE ... SET <fields>, version = version + 1, updated_at = now WHERE id = %s AND version = %s`.

        Raises `VersionConflict(current_version)` if the stored version is not `expected_version` (or the row is
        gone, in which case `current_version` is None). On success `self.version` is the new version.
        `update_fields` limits the written columns (default: every concrete non-primary-key field).
        """
        model = type(self)
        excluded = {"id", "version", "created_at", "updated_at"}
        concrete = {f.name: f for f in model._meta.concrete_fields}
        if update_fields is None:
            names = [f.attname for name, f in concrete.items() if name not in excluded]
        else:
            unknown = set(update_fields) - set(concrete)
            if unknown:
                raise ValueError(f"Unknown fields for {model.__name__}: {sorted(unknown)}")
            names = [concrete[name].attname for name in update_fields if name not in excluded]

        now = timezone.now()
        values: dict[str, Any] = {name: getattr(self, name) for name in names}
        values["version"] = models.F("version") + 1
        values["updated_at"] = now
        updated = model._base_manager.filter(pk=self.pk, version=expected_version).update(**values)
        if updated == 0:
            current = model._base_manager.filter(pk=self.pk).values_list("version", flat=True).first()
            raise VersionConflict(current)
        self.version = expected_version + 1
        self.updated_at = now


class IdempotencyRecord(BaseModel):
    """One `Idempotency-Key` per scope (`user:<uuid>` or `ip:<addr>`); keeps the first response for replay."""

    class State(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"

    user = models.ForeignKey("accounts.User", null=True, on_delete=models.PROTECT, related_name="idempotency_records")
    scope = models.CharField(max_length=64)
    key = models.CharField(max_length=255)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=512)
    request_hash = models.CharField(max_length=64)
    state = models.CharField(max_length=12, choices=State.choices, default=State.IN_PROGRESS)
    response_status = models.PositiveSmallIntegerField(null=True)
    response_body = models.JSONField(null=True)
    response_headers = models.JSONField(default=dict)
    expires_at = models.DateTimeField(db_index=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["scope", "key"], name="platform_idempotency_scope_key_uniq"),
            models.CheckConstraint(
                condition=models.Q(state__in=["in_progress", "completed"]), name="platform_idempotency_state_valid"
            ),
        ]


class PlatformSetting(BaseModel):
    """A runtime override of an operating switch or threshold. Keys, types and defaults live in `settings_registry`;
    no row means the default applies. Read through `crowdraise.platform.settings`, never directly."""

    key = models.CharField(max_length=64, unique=True)
    value = models.JSONField(null=True)  # null is a real value (AI_MONTHLY_BUDGET unset); no row means the default
    value_type = models.CharField(max_length=16)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reason = models.TextField(blank=True)

    class Meta(BaseModel.Meta):
        db_table = "platform_setting"

    def __str__(self) -> str:
        return self.key


class AiBudgetPeriod(BaseModel):
    """One calendar month (UTC) of AI and hosting spend against the `AI_MONTHLY_BUDGET` setting (PLAT-F21)."""

    class Level(models.TextChoices):
        NORMAL = "normal", "Normal"
        ALERT = "alert", "Alert (70%)"
        DEGRADE_1 = "degrade_1", "Degrade 1 (85%)"
        DEGRADE_2 = "degrade_2", "Degrade 2 (95%)"
        ESSENTIAL_ONLY = "essential_only", "Essential only (100%)"

    month = models.CharField(max_length=7, unique=True)  # YYYY-MM, UTC
    budget_minor = models.BigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3)
    spent_minor = models.BigIntegerField(default=0)
    level = models.CharField(max_length=16, choices=Level.choices, default=Level.NORMAL)
    level_changed_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "platform_ai_budget_period"
        constraints = [
            models.CheckConstraint(condition=models.Q(spent_minor__gte=0), name="ai_budget_spent_not_negative"),
            models.CheckConstraint(
                condition=models.Q(level__in=["normal", "alert", "degrade_1", "degrade_2", "essential_only"]),
                name="ai_budget_level_valid",
            ),
        ]


class AiCostEntry(BaseModel):
    """One metered cost: an LLM call or a hosting amount entered by hand. Feeds spend by feature (ADMN-F01)."""

    class Kind(models.TextChoices):
        LLM = "llm", "LLM call"
        HOSTING = "hosting", "Hosting"

    period = models.ForeignKey(AiBudgetPeriod, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    task = models.CharField(max_length=64, blank=True)
    model = models.CharField(max_length=64, blank=True)
    input_tokens = models.IntegerField(default=0)
    output_tokens = models.IntegerField(default=0)
    amount_minor = models.BigIntegerField()
    currency = models.CharField(max_length=3)
    ref = models.CharField(max_length=200, blank=True)
    user_id = models.UUIDField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "platform_ai_cost_entry"
        indexes = [models.Index(fields=["period", "task"], name="ai_cost_period_task_idx")]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_minor__gte=0), name="ai_cost_amount_not_negative"),
            models.CheckConstraint(condition=models.Q(kind__in=["llm", "hosting"]), name="ai_cost_kind_valid"),
        ]
