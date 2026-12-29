from typing import Any, ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.errors import DomainError
from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel


class ContractTemplate(BaseModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved by counsel"
        RETIRED = "retired", "Retired"

    # What counsel approved. It never changes after approval: an edit makes a new version.
    IMMUTABLE: ClassVar[frozenset[str]] = frozenset(
        {"key", "version", "title", "instrument", "body", "clauses", "required_terms", "governing_law", "text_hash"}
    )

    key = models.SlugField(max_length=60)
    version = models.PositiveIntegerField()
    title = models.CharField(max_length=120)
    instrument = models.CharField(max_length=20)
    body = models.TextField()
    # Structured templates only (LEGAL-F02). `body` is then the same text in one piece.
    clauses = models.JSONField(default=list, blank=True)
    required_terms = models.JSONField(default=list, blank=True)
    governing_law = models.CharField(max_length=60, default="Delaware")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    counsel_name = models.CharField(max_length=120, blank=True, default="")
    counsel_firm = models.CharField(max_length=120, blank=True, default="")
    approved_at = models.DateField(null=True)
    approval_document = models.ForeignKey("files.Document", on_delete=models.PROTECT, null=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    text_hash = models.CharField(max_length=64, blank=True, default="")
    retired_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["key", "version"], name="legal_template_version_unique"),
            models.UniqueConstraint(
                fields=["instrument"],
                condition=models.Q(status="approved"),
                name="legal_active_template_unique",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="approved")
                | (
                    models.Q(approved_at__isnull=False, approval_document__isnull=False, approved_by__isnull=False)
                    & ~models.Q(counsel_name="")
                    & ~models.Q(counsel_firm="")
                    & ~models.Q(text_hash="")
                ),
                name="legal_approved_template_has_counsel",
            ),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        fields = kwargs.get("update_fields")
        if not self._state.adding and (fields is None or self.IMMUTABLE & set(fields)):
            stored = ContractTemplate.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if stored not in (None, self.Status.DRAFT):
                raise DomainError("template_not_editable", "An approved template cannot change.", 409)
        super().save(*args, **kwargs)


class ContractVersion(BaseModel):
    class DraftSource(models.TextChoices):
        AI_GENERATED = "ai_generated", "AI-generated draft"
        TEMPLATE_APPROVED = "template_approved", "Counsel-approved template"
        STRUCTURED_DRAFT = "structured_draft", "Structured agreement draft"
        MANUAL_EDIT = "manual_edit", "Party-edited draft"

    class ReviewStatus(models.TextChoices):
        UNREVIEWED_AI_DRAFT = "unreviewed_ai_draft", "AI-generated draft (not legally reviewed)"
        PARTY_EDITED_DRAFT = "party_edited_draft", "Edited draft (pending mutual approval)"
        LEGALLY_REVIEWED_DRAFT = "legally_reviewed_draft", "Template-backed draft (pending mutual approval)"
        MUTUALLY_APPROVED = "mutually_approved", "Mutually approved draft"
        LEGALLY_REVIEWED_FINAL = "legally_reviewed_final", "Finalized legally reviewed agreement"

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    template = models.ForeignKey(ContractTemplate, on_delete=models.PROTECT, null=True, blank=True)
    content = models.TextField()
    clauses = models.JSONField(default=list, blank=True)
    draft_source = models.CharField(
        max_length=32, choices=DraftSource.choices, default=DraftSource.AI_GENERATED
    )
    ai_generated = models.BooleanField(default=True)
    legal_review_status = models.CharField(
        max_length=32, choices=ReviewStatus.choices, default=ReviewStatus.UNREVIEWED_AI_DRAFT
    )
    change_summary = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    transcript_message_count = models.PositiveIntegerField(default=0)
    finalized_at = models.DateTimeField(null=True, blank=True)
    pdf_document = models.ForeignKey("files.Document", on_delete=models.PROTECT)
    pdf_sha256 = models.CharField(max_length=64)
    checks_completed_at = models.DateTimeField()
    superseded_at = models.DateTimeField(null=True)
    # SHA-256 of the title, text and clauses. Blank for versions made before LEGAL-F03.
    sha256 = models.CharField(max_length=64, blank=True, default="")
    draft_round = models.PositiveSmallIntegerField(default=1)  # 2 for the redraft after a failed AI review
    free_text = models.JSONField(default=dict, blank=True)  # the AI-written values of a structured template
    numeric_check = models.JSONField(null=True)
    template_diff = models.JSONField(null=True)
    # The full AI review, with issue text. Parties only ever see its counts (LEGAL-A7).
    review_report = models.JSONField(null=True)

    # What both parties read and approve. It never changes: an edit makes a new version.
    IMMUTABLE: ClassVar[frozenset[str]] = frozenset(
        {
            "contract",
            "number",
            "template",
            "content",
            "clauses",
            "draft_source",
            "pdf_document",
            "pdf_sha256",
            "sha256",
            "free_text",
        }
    )

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["contract", "number"], name="legal_contract_version_unique"),
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        fields = kwargs.get("update_fields")
        if not self._state.adding and (fields is None or self.IMMUTABLE & set(fields)):
            raise ValueError("A contract version cannot be changed. Create a new version.")
        super().save(*args, **kwargs)


class ContractApproval(BaseModel):
    version = models.ForeignKey(ContractVersion, on_delete=models.PROTECT, related_name="approvals")
    party = models.CharField(max_length=10)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["version", "party"], name="legal_party_approval_unique"),
        ]


class ContractChangeRequest(BaseModel):
    version = models.ForeignKey(ContractVersion, on_delete=models.PROTECT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = EncryptedTextField()


class ESignEnvelope(BaseModel):
    class Status(models.TextChoices):
        SUBMITTING = "submitting"
        SENT = "sent"
        FINALIZING = "completed_pending_finalize"
        COMPLETED = "completed"
        FAILED = "failed"

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT)
    version = models.ForeignKey(ContractVersion, on_delete=models.PROTECT)
    document_id = models.CharField(max_length=100, null=True, unique=True)
    environment = models.CharField(max_length=8)
    status = models.CharField(max_length=30, choices=Status, default=Status.SUBMITTING)
    expires_at = models.DateTimeField()
    provider_confirmed_at = models.DateTimeField(null=True)
    signed_document = models.ForeignKey("files.Document", on_delete=models.PROTECT, null=True)
    completed_at = models.DateTimeField(null=True)
    failure_reason = models.CharField(max_length=30, blank=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(
                fields=["contract"],
                condition=~models.Q(status="failed"),
                name="legal_active_envelope_unique",
            ),
        ]


class SignatureRecord(BaseModel):
    envelope = models.ForeignKey(ESignEnvelope, on_delete=models.PROTECT, related_name="signatures")
    party = models.CharField(max_length=10)
    signer_email = EncryptedTextField()
    provider_signer_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=12, default="sent")
    signed_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["envelope", "party"], name="legal_envelope_party_unique"),
        ]


class ESignWebhookEvent(BaseModel):
    event_id = models.CharField(max_length=100, unique=True)
    envelope = models.ForeignKey(ESignEnvelope, on_delete=models.PROTECT)
    kind = models.CharField(max_length=100)


class Party(models.TextChoices):
    FOUNDER = "founder", "Founder"
    INVESTOR = "investor", "Investor"


class LegalRiskReport(BaseModel):
    """One party's private risk report (SEC-3). Append-only: a refresh adds a row. Never register it in the admin."""

    class Source(models.TextChoices):
        CURRENT_TERMS = "current_terms", "Terms under negotiation"
        CONFIRMED_SUMMARY = "confirmed_summary", "Confirmed deal summary"

    deal = models.ForeignKey("deals.Deal", on_delete=models.PROTECT, related_name="+")
    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT, null=True, related_name="+")
    party = models.CharField(max_length=10, choices=Party.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    terms_hash = models.CharField(max_length=64)
    source = models.CharField(max_length=20, choices=Source.choices)
    summary = models.CharField(max_length=800)
    risks = models.JSONField(default=list)
    jurisdiction = models.CharField(max_length=10)
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=80)
    ai_prompt_version = models.CharField(max_length=80)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["deal", "party", "-created_at"], name="legal_risk_latest_idx"),
        ]


class LegalQA(BaseModel):
    """A private legal question and its answer. Both texts are encrypted at rest."""

    report = models.ForeignKey(LegalRiskReport, on_delete=models.PROTECT, null=True, related_name="+")
    deal = models.ForeignKey("deals.Deal", on_delete=models.PROTECT, related_name="+")
    party = models.CharField(max_length=10, choices=Party.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    question = EncryptedTextField()
    answer = EncryptedTextField()
    ai_model = models.CharField(max_length=80)
    ai_prompt_version = models.CharField(max_length=80)

    class Meta(BaseModel.Meta):
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["user", "-created_at"], name="legal_qa_user_idx"),
        ]


class AiReviewHold(BaseModel):
    """The AI review put this version's contract on hold. One row per version, so a cleared hold never comes back."""

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT, related_name="+")
    version = models.OneToOneField(ContractVersion, on_delete=models.PROTECT, related_name="review_hold")
    high_issue_ids = models.JSONField(default=list)


class LegalBriefing(BaseModel):
    """One party's private explanation of one contract version (SEC-3). Never register it in the admin."""

    contract = models.ForeignKey("contracts.Contract", on_delete=models.PROTECT, related_name="+")
    version = models.ForeignKey(ContractVersion, on_delete=models.PROTECT, related_name="+")
    party = models.CharField(max_length=10, choices=Party.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    protections = models.JSONField(default=list)
    obligations = models.JSONField(default=list)
    risks = models.JSONField(default=list)
    deadlines = models.JSONField(default=list)
    scenarios = models.JSONField(default=list)
    plain_text = models.TextField()
    reading_ease = models.DecimalField(max_digits=5, decimal_places=1)
    readability_ok = models.BooleanField()
    ai_generated = models.BooleanField(default=True)
    ai_model = models.CharField(max_length=80)
    ai_prompt_version = models.CharField(max_length=80)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["version", "party"], name="legal_briefing_unique"),
        ]


class DealRecord(BaseModel):
    """What was agreed and signed. A database trigger refuses every UPDATE and DELETE."""

    contract = models.OneToOneField("contracts.Contract", on_delete=models.PROTECT, related_name="+")
    deal = models.ForeignKey("deals.Deal", on_delete=models.PROTECT, related_name="+")
    summary_version = models.PositiveIntegerField()
    contract_version = models.PositiveIntegerField()
    contract_version_sha256 = models.CharField(max_length=64, blank=True)
    summary_snapshot = models.JSONField()
    template = models.JSONField(null=True)
    fees = models.JSONField(default=dict)
    signed_pdf = models.ForeignKey("files.Document", on_delete=models.PROTECT, related_name="+")
    signed_pdf_sha256 = models.CharField(max_length=64)
    envelope_id = models.CharField(max_length=100)
    signature_record_ids = models.JSONField(default=list)
    signatures = models.JSONField(default=list)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if not self._state.adding:
            raise ValueError("Deal records are immutable.")
        super().save(*args, **kwargs)
