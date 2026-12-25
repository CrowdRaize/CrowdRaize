from typing import ClassVar

from django.conf import settings
from django.db import models

from crowdraise.platform.models import BaseModel


class Document(BaseModel):
    class Kind(models.TextChoices):
        CV = "cv", "CV"
        ID_FRONT = "id_front", "ID front"
        ID_BACK = "id_back", "ID back"
        SELFIE = "selfie", "Selfie"
        PNL_ATTACHMENT = "pnl_attachment", "P&L attachment"
        MILESTONE_EVIDENCE = "milestone_evidence", "Milestone evidence"
        KB_SOURCE = "kb_source", "Knowledge-base source"
        AGENT_PACKAGE = "agent_package", "Agent package"
        PITCH_ARTIFACT = "pitch_artifact", "Pitch document"
        OTHER = "other", "Other"
        TEMPLATE_APPROVAL = "template_approval", "Template approval"
        CONTRACT_PDF = "contract_pdf", "Contract PDF"
        SIGNED_CONTRACT = "signed_contract", "Signed contract"

    class UploadStatus(models.TextChoices):
        PRESIGNED = "presigned", "Presigned"
        UPLOADED = "uploaded", "Uploaded"

    class ScanStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        CLEAN = "clean", "Clean"
        INFECTED = "infected", "Infected"
        ERROR = "error", "Error"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents")
    kind = models.CharField(max_length=32, choices=Kind.choices)
    filename = models.CharField(max_length=255)
    s3_key = models.CharField(max_length=512, unique=True)
    declared_mime = models.CharField(max_length=127)
    mime = models.CharField(max_length=127, blank=True)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64, blank=True)
    upload_status = models.CharField(max_length=12, choices=UploadStatus.choices, default=UploadStatus.PRESIGNED)
    scan_status = models.CharField(max_length=12, choices=ScanStatus.choices, default=ScanStatus.PENDING)
    scanned_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)

    class Meta(BaseModel.Meta):
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(upload_status__in=["presigned", "uploaded"]),
                name="files_document_upload_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(scan_status__in=["pending", "clean", "infected", "error"]),
                name="files_document_scan_status_valid",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["owner", "kind"], name="files_document_owner_kind")
        ]
