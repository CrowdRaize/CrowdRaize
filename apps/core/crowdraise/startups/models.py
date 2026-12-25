from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.onboarding.constants import INDUSTRIES, STAGES
from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel, VersionedModel


class StartupStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PITCHING = "pitching", "Pitching"
    READY = "ready", "Ready"
    PUBLISHED = "published", "Published"
    FUNDED = "funded", "Funded"
    CLOSED = "closed", "Closed"


class ModerationState(models.TextChoices):
    VISIBLE = "visible", "Visible"
    HIDDEN = "hidden", "Hidden"
    REMOVED = "removed", "Removed"


PUBLIC_STATUSES = (StartupStatus.PUBLISHED, StartupStatus.FUNDED, StartupStatus.CLOSED)


class Startup(VersionedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="startups")
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=100, unique=True)
    tagline = models.CharField(max_length=140, blank=True, default="")
    industry = models.CharField(max_length=20, choices=[(i, i) for i in INDUSTRIES])
    stage = models.CharField(max_length=20, choices=[(s, s) for s in STAGES])
    status = models.CharField(max_length=20, choices=StartupStatus.choices, default=StartupStatus.DRAFT, db_index=True)
    funding_ask_minor = models.BigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    equity_offered_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    live_demo_url = models.URLField(max_length=500, null=True, blank=True)
    moderation_state = models.CharField(
        max_length=10, choices=ModerationState.choices, default=ModerationState.VISIBLE, db_index=True
    )
    moderation_case_id = models.UUIDField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    # PITCH-F14 gives these rules and endpoints.
    legal_entity_name = models.CharField(max_length=200, null=True, blank=True)
    entity_state = models.CharField(max_length=2, null=True, blank=True)
    ein = EncryptedTextField(null=True, blank=True)
    form_d_reference = models.CharField(max_length=100, null=True, blank=True)
    form_d_filed_at = models.DateTimeField(null=True, blank=True)
    form_d_due_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta(VersionedModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["status", "moderation_state"])]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(equity_offered_pct__isnull=True)
                | (models.Q(equity_offered_pct__gt=0) & models.Q(equity_offered_pct__lte=100)),
                name="startups_equity_range",
            )
        ]

    def __str__(self) -> str:
        return self.name


class PitchSession(VersionedModel):
    startup = models.OneToOneField(Startup, on_delete=models.CASCADE, related_name="pitch_session")
    steps = models.JSONField(default=list)
    answers = models.JSONField(default=dict)
    transcript = models.JSONField(default=list)
    progress_pct = models.PositiveSmallIntegerField(default=0)
    current_step = models.CharField(max_length=30, null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)


class ProjectContext(BaseModel):
    startup = models.ForeignKey(Startup, on_delete=models.CASCADE, related_name="contexts")
    version = models.PositiveIntegerField()
    content = models.JSONField()
    markdown = models.TextField()
    source_hash = models.CharField(max_length=64)
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=100, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=100, blank=True, default="pitch_turn@v1")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["startup", "version"], name="startups_context_version_unique")
        ]


class Artifact(BaseModel):
    class Kind(models.TextChoices):
        FEASIBILITY = "feasibility", "Feasibility report"
        DECK = "deck", "Pitch deck"
        PROPOSAL = "proposal", "Proposal"
        SUMMARY = "summary", "Executive summary"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        GENERATING = "generating", "Generating"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    startup = models.ForeignKey(Startup, on_delete=models.CASCADE, related_name="artifacts")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    version = models.PositiveIntegerField()
    context_version = models.PositiveIntegerField()
    content = models.JSONField(null=True, blank=True)
    file = models.ForeignKey("files.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    format = models.CharField(max_length=4, choices=[("pdf", "pdf"), ("pptx", "pptx")])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED, db_index=True)
    job = models.ForeignKey("jobs.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    error = models.TextField(blank=True, default="")
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=100, blank=True, default="")
    ai_prompt_version = models.CharField(max_length=100, blank=True, default="")
    template_version = models.CharField(max_length=60)
    quality = models.JSONField(default=dict)
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [models.Index(fields=["startup", "kind", "-version"])]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["startup", "kind", "version"], name="startups_artifact_version_unique")
        ]

    def save(self, *args: object, **kwargs: object) -> None:
        if not self.quality:
            self.quality = {"status": "unchecked", "attempts": 0}
        super().save(*args, **kwargs)  # type: ignore[arg-type]


class QaRun(BaseModel):
    """One QA gate run (PITCH-F13): the report plus the numbers `qa.last_run()` shows to admins."""

    run_id = models.CharField(max_length=40, unique=True)
    mode = models.CharField(max_length=10)
    stage = models.CharField(max_length=40, blank=True)
    mean_weighted = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    passed = models.BooleanField(default=False)
    report = models.JSONField(default=dict)
    commit_ref = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-created_at"]
