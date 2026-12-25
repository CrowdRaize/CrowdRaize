from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.fields import EncryptedTextField
from crowdraise.platform.models import BaseModel


class ContractTemplate(BaseModel):
    key = models.SlugField(max_length=60)
    version = models.PositiveIntegerField()
    title = models.CharField(max_length=120)
    instrument = models.CharField(max_length=20)
    body = models.TextField()
    counsel_name = models.CharField(max_length=120)
    counsel_firm = models.CharField(max_length=120)
    approved_at = models.DateField()
    approval_document = models.ForeignKey("files.Document", on_delete=models.PROTECT)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    text_hash = models.CharField(max_length=64)
    retired_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["key", "version"], name="legal_template_version_unique"),
            models.UniqueConstraint(
                fields=["instrument"],
                condition=models.Q(retired_at__isnull=True),
                name="legal_active_template_unique",
            ),
        ]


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

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.UniqueConstraint(fields=["contract", "number"], name="legal_contract_version_unique"),
        ]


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
