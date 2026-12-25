from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.models import BaseModel


class IndexRecord(BaseModel):
    """What is in Chroma, one row per source, always pointing at the latest version (ADVS-A3)."""

    class SourceType(models.TextChoices):
        CONTEXT = "context"
        ARTIFACT = "artifact"
        FOUNDER_DOC = "founder_doc"
        KB_DOC = "kb_doc"

    class Status(models.TextChoices):
        PENDING = "pending"
        INDEXED = "indexed"
        FAILED = "failed"

    startup = models.ForeignKey(
        "startups.Startup", null=True, blank=True, on_delete=models.CASCADE, related_name="index_records"
    )
    source_type = models.CharField(max_length=20, choices=SourceType.choices)
    source_key = models.CharField(max_length=120)
    source_id = models.UUIDField()
    source_version = models.PositiveIntegerField()
    collection = models.CharField(max_length=80)
    chunk_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    indexed_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=60, blank=True, default="")
    attempts = models.PositiveIntegerField(default=0)
    content_hash = models.CharField(max_length=64, blank=True, default="")

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["status", "updated_at"])]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["collection", "source_type", "source_key"], name="advisory_indexrecord_source_unique"
            )
        ]


class AdvisorySession(BaseModel):
    class Mode(models.TextChoices):
        INVESTOR_DD = "investor_dd"
        FOUNDER_ADVISOR = "founder_advisor"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="advisory_sessions")
    startup = models.ForeignKey("startups.Startup", on_delete=models.CASCADE, related_name="advisory_sessions")
    mode = models.CharField(max_length=20, choices=Mode.choices)
    title = models.CharField(max_length=80, default="New conversation")
    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["user", "startup", "-created_at"])]


class AdvisoryMessage(BaseModel):
    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    class Route(models.TextChoices):
        KB = "kb"
        WEB = "web"
        NONE = "none"

    session = models.ForeignKey(AdvisorySession, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    route = models.CharField(max_length=4, choices=Route.choices, null=True, blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    citations = models.JSONField(default=list, blank=True)
    ai_generated = models.BooleanField(default=False)
    ai_model = models.CharField(max_length=80, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=80, blank=True, default="")
    usage = models.JSONField(default=dict, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["session", "created_at"])]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~models.Q(role="assistant") | models.Q(route__isnull=False),
                name="advisory_assistant_message_has_route",
            )
        ]
