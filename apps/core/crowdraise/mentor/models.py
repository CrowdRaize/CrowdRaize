from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone

from crowdraise.platform.models import BaseModel


class KnowledgeDoc(BaseModel):
    """One curated document in `kb_global` (MENT-F01). Removing it leaves a tombstone, so a seed is not recreated."""

    class Topic(models.TextChoices):
        FUNDRAISING = "fundraising"
        PMF = "pmf"
        GTM = "gtm"
        LEGAL_US = "legal_us"
        FINANCIAL_MODELLING = "financial_modelling"
        OTHER = "other"

    class Status(models.TextChoices):
        PENDING = "pending"
        INDEXED = "indexed"
        FAILED = "failed"

    class FailureCode(models.TextChoices):
        EXTRACTION_FAILED = "extraction_failed"
        EMPTY_TEXT = "empty_text"
        TEXT_TOO_LARGE = "text_too_large"
        INDEX_FAILED = "index_failed"

    title = models.CharField(max_length=200)
    source = models.CharField(max_length=500)
    topic = models.CharField(max_length=24, choices=Topic.choices)
    document = models.ForeignKey(
        "files.Document", null=True, blank=True, on_delete=models.PROTECT, related_name="knowledge_docs"
    )
    seed_key = models.CharField(max_length=120, null=True, blank=True, unique=True)
    curated = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    failure_code = models.CharField(max_length=40, choices=FailureCode.choices, blank=True, default="")
    chunk_count = models.PositiveIntegerField(default=0)
    text_chars = models.PositiveIntegerField(default=0)
    content_sha256 = models.CharField(max_length=64, blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    indexed_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["document"],
                condition=models.Q(deleted_at__isnull=True, document__isnull=False),
                name="mentor_knowledgedoc_document_unique",
            )
        ]


class MentorThread(BaseModel):
    """The one conversation a founder has about one startup (MENT-F02)."""

    founder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mentor_threads")
    startup = models.ForeignKey("startups.Startup", on_delete=models.PROTECT, related_name="mentor_threads")
    summary_memory = models.TextField(blank=True, default="")
    # Everything up to and including this message is covered by `summary_memory` (MENT-F04).
    summarized_until = models.ForeignKey(
        "mentor.MentorMessage", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    summary_stale = models.BooleanField(default=False)
    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["founder", "startup"], name="mentor_thread_founder_startup_unique")
        ]


class MentorMessage(BaseModel):
    class Role(models.TextChoices):
        USER = "user"
        ASSISTANT = "assistant"

    class Route(models.TextChoices):
        KB = "kb"
        WEB = "web"
        NONE = "none"

    # Set by `services.ask`, strictly increasing within a thread: the summary pointer and history order rely on it.
    created_at = models.DateTimeField(default=timezone.now, db_index=True, editable=False)
    thread = models.ForeignKey(MentorThread, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    steps = models.JSONField(default=list, blank=True)
    route = models.CharField(max_length=4, choices=Route.choices, null=True, blank=True)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    citations = models.JSONField(default=list, blank=True)
    ai_generated = models.BooleanField(default=False)
    ai_model = models.CharField(max_length=64, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=80, blank=True, default="")
    usage = models.JSONField(default=dict, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["thread", "-created_at"])]


class MentorActionItem(BaseModel):
    """A step the founder tracks (MENT-F03). The message keeps its own copy of what was said."""

    class Status(models.TextChoices):
        OPEN = "open"
        DONE = "done"
        DISMISSED = "dismissed"

    founder = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="mentor_items")
    startup = models.ForeignKey("startups.Startup", on_delete=models.PROTECT, related_name="mentor_items")
    source_message = models.ForeignKey(MentorMessage, on_delete=models.PROTECT, related_name="action_items")
    text = models.CharField(max_length=200)
    measurable_outcome = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    completed_at = models.DateTimeField(null=True, blank=True)
    status_changed_at = models.DateTimeField(null=True, blank=True)
    last_followup_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["startup", "founder", "status", "-created_at"])]
