"""ONBD models: profiles (F01), wizard state (F02), interview (F03), CV extraction (F04), verification cases (F06)
and accreditation checks (F13). Personal data (phone, date of birth, interview and CV text) is encrypted at rest."""

from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.onboarding.constants import INVESTOR_TYPES, RISK_APPETITES
from crowdraise.platform.fields import EncryptedJSONField, EncryptedTextField
from crowdraise.platform.models import BaseModel

USER = settings.AUTH_USER_MODEL


def _choices(values: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(v, v) for v in values]


class PersonalDetails(BaseModel):
    """Basics that do not live on `User`. Phone and date of birth are encrypted (ISO date string)."""

    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="personal_details")
    state = models.CharField(max_length=2, blank=True)
    phone = EncryptedTextField(null=True, blank=True)
    date_of_birth = EncryptedTextField(null=True, blank=True)


class _ProfileBase(BaseModel):
    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="%(class)s")
    completeness_pct = models.PositiveSmallIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        abstract = True


class FounderProfile(_ProfileBase):
    headline = models.CharField(max_length=120, blank=True)
    background = models.TextField(blank=True)
    skills = models.JSONField(default=list)
    education = models.JSONField(default=list)
    startup_history = models.JSONField(null=True, blank=True)  # null = never answered, [] = no previous startups
    links = models.JSONField(default=dict)


class InvestorProfile(_ProfileBase):
    background = models.TextField(blank=True)
    investor_type = models.CharField(max_length=16, blank=True, choices=_choices(INVESTOR_TYPES))
    industries = models.JSONField(default=list)
    stages = models.JSONField(default=list)
    ticket_min_minor = models.BigIntegerField(null=True, blank=True)
    ticket_max_minor = models.BigIntegerField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    risk_appetite = models.CharField(max_length=8, blank=True, choices=_choices(RISK_APPETITES))
    portfolio_history = models.JSONField(default=list)
    accreditation_ref = models.UUIDField(null=True, blank=True, unique=True)  # opaque id sent to the provider (F13)


class EngineerProfile(_ProfileBase):
    headline = models.CharField(max_length=120, blank=True)
    background = models.TextField(blank=True)
    skills = models.JSONField(default=list)
    links = models.JSONField(default=dict)


class OnboardingState(BaseModel):
    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="onboarding_state")
    role = models.CharField(max_length=20)
    steps = models.JSONField(default=list)  # [{"key", "status", "updated_at"}]
    current_step = models.CharField(max_length=32, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)


class OnboardingInterview(BaseModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        COMPLETED = "completed", "Completed"
        ABANDONED = "abandoned", "Abandoned"

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="onboarding_interviews")
    role = models.CharField(max_length=20)
    turns = EncryptedJSONField(default=list)
    extracted_fields = EncryptedJSONField(default=dict)
    user_turns = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    last_activity_at = models.DateTimeField()
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=64, blank=True)
    ai_prompt_version = models.CharField(max_length=64, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user"], condition=models.Q(status="active"), name="onboarding_one_active_interview"
            )
        ]


class CVExtraction(BaseModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        EXTRACTED = "extracted", "Extracted"
        FAILED = "failed", "Failed"
        APPLIED = "applied", "Applied"

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="cv_extractions")
    document = models.ForeignKey("files.Document", on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=20)
    raw_text = EncryptedTextField(null=True, blank=True)
    truncated = models.BooleanField(default=False)
    suggested_fields = EncryptedJSONField(default=dict)
    accepted_fields = EncryptedJSONField(default=dict)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    error_code = models.CharField(max_length=64, blank=True)
    job = models.ForeignKey("jobs.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=64, blank=True)
    ai_prompt_version = models.CharField(max_length=64, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)


OPEN_CASE_STATUSES = ("submitted", "auto_passed", "needs_review", "document_requested")


class VerificationCase(BaseModel):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        AUTO_PASSED = "auto_passed", "Auto passed"
        NEEDS_REVIEW = "needs_review", "Needs review"
        DOCUMENT_REQUESTED = "document_requested", "Document requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    class IdType(models.TextChoices):
        DRIVERS_LICENCE = "drivers_licence", "Driver's licence"
        STATE_ID = "state_id", "State ID"
        PASSPORT = "passport", "Passport"

    class CheckMode(models.TextChoices):
        AI_PROVIDER = "ai_provider", "AI provider"
        NON_AI = "non_ai", "Non-AI"

    user = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="verification_cases")
    attempt = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.SUBMITTED)
    id_document_type = models.CharField(max_length=20, choices=IdType.choices)
    documents = models.JSONField(default=dict)  # {"id_front": uuid, "id_back": uuid, "selfie": uuid}
    superseded_documents = models.JSONField(default=list)
    image_hashes = models.JSONField(default=dict)  # {document_id: sha256}
    checks = models.JSONField(default=dict)
    confidence = models.DecimalField(max_digits=4, decimal_places=3, null=True, blank=True)
    check_mode = models.CharField(max_length=12, choices=CheckMode.choices, blank=True)
    reason = models.TextField(blank=True)
    requested_documents = models.JSONField(default=list)
    reviewer = models.ForeignKey(USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    queued_at = models.DateTimeField(null=True, blank=True)
    pending_notice_sent_at = models.DateTimeField(null=True, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    images_deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status__in=OPEN_CASE_STATUSES),
                name="onboarding_one_open_verification_case",
            )
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["status", "queued_at"], name="onboarding_case_queue_idx")
        ]


class AccreditationCheck(BaseModel):
    class Method(models.TextChoices):
        INCOME = "income", "Income"
        NET_WORTH = "net_worth", "Net worth"
        PROFESSIONAL_LICENCE = "professional_licence", "Professional licence"
        ENTITY = "entity", "Entity"
        THIRD_PARTY_LETTER = "third_party_letter", "Third-party letter"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    investor = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="accreditation_checks")
    provider = models.CharField(max_length=32)
    method = models.CharField(max_length=24, choices=Method.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    provider_ref = models.CharField(max_length=128)
    redirect_url = models.CharField(max_length=1000, blank=True)
    started_at = models.DateTimeField()
    verified_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    letter_document = models.ForeignKey(
        "files.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    expiry_reminder_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["provider", "provider_ref"], name="onboarding_accreditation_ref_uniq"),
            models.UniqueConstraint(
                fields=["investor"],
                condition=models.Q(status="pending"),
                name="onboarding_one_pending_accreditation",
            ),
        ]


class AccreditationWebhookEvent(BaseModel):
    provider = models.CharField(max_length=32)
    event_id = models.CharField(max_length=128)
    accreditation_check = models.ForeignKey(
        AccreditationCheck, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    received_at = models.DateTimeField(auto_now_add=True)
    outcome = models.CharField(max_length=32)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="onboarding_webhook_event_uniq")
        ]
