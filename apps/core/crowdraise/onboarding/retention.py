"""KYC image retention (ONBD-F12): ID photos and selfies are deleted some days after an account closes.

An account is closed for KYC purposes when it is deactivated (closure time: `deleted_at`), or when it is rejected,
its latest case is the rejected one and 90 days (the resubmission window) have passed since the decision. Purge time is
closure plus `KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE`. Only the images go: hashes, result, reviewer and timestamps stay
in the audit log, and the `Document` rows stay with `deleted_at` set. Nothing else is derived from the images."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.onboarding.models import VerificationCase
from crowdraise.platform import settings as platform_settings

logger = structlog.get_logger(__name__)

RESUBMISSION_WINDOW = timedelta(days=90)
BATCH = 100
KINDS = ("id_front", "id_back", "selfie")


@dataclass
class PurgeReport:
    users_checked: int = 0
    users_purged: int = 0
    documents_deleted: int = 0
    skipped_not_closed: int = 0
    errors: int = 0


def closure_time(user: User) -> datetime | None:
    """When the account closed for KYC purposes, or None while it is not closed."""
    if user.status == UserStatus.DEACTIVATED:
        return user.deleted_at
    if user.status == UserStatus.REJECTED:
        latest = VerificationCase.objects.filter(user=user).order_by("-attempt").first()
        if latest and latest.status == VerificationCase.Status.REJECTED and latest.decided_at:
            return latest.decided_at + RESUBMISSION_WINDOW
    return None


def purge_time(user: User) -> datetime | None:
    closed = closure_time(user)
    if closed is None:
        return None
    days = int(platform_settings.get("KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE"))
    return closed + timedelta(days=days)


def _document_ids(case: VerificationCase) -> list[str]:
    ids = [case.documents.get(k) for k in KINDS if case.documents.get(k)]
    return [str(i) for i in [*ids, *case.superseded_documents]]


def _purge_user(user_id: Any, now: datetime, dry_run: bool, report: PurgeReport) -> None:
    with transaction.atomic():
        user = User.objects.select_for_update(no_key=True).get(
            pk=user_id
        )  # re-checked here: a reactivated account is never purged
        due_at = purge_time(user)
        if due_at is None or now < due_at:
            report.skipped_not_closed += 1
            return
        cases = list(
            VerificationCase.objects.select_for_update(skip_locked=True).filter(
                user=user, images_deleted_at__isnull=True
            )
        )
        purged_any = False
        for case in cases:
            documents = list(Document.objects.filter(pk__in=_document_ids(case), deleted_at__isnull=True))
            if dry_run:
                report.documents_deleted += len(documents)
                logger.info("kyc.purge_would_delete", case_id=str(case.pk), documents=len(documents))
                purged_any = purged_any or bool(cases)
                continue
            hashes = dict(case.image_hashes)
            failed = False
            for document in documents:
                hashes.setdefault(str(document.pk), document.sha256)  # keep the hash before the object goes
            case.image_hashes = hashes
            for document in documents:
                try:
                    storage.delete(document)
                    report.documents_deleted += 1
                except Exception:  # noqa: BLE001 - one failing object must not stop the run; it is retried next time
                    logger.exception("kyc.purge_failed", document_id=str(document.pk))
                    report.errors += 1
                    failed = True
            if failed:
                case.save(update_fields=["image_hashes", "updated_at"])
                continue
            case.images_deleted_at = now
            case.save(update_fields=["image_hashes", "images_deleted_at", "updated_at"])
            purged_any = True
            if documents:
                audit.record(
                    actor=None,
                    action="verification.images_deleted",
                    target_type="verification_case",
                    target_id=case.pk,
                    data={
                        "case_id": str(case.pk),
                        "user_id": str(user.pk),
                        "document_hashes": {str(d.pk): hashes.get(str(d.pk), "") for d in documents},
                        "result": case.status,
                        "reviewer_id": str(case.reviewer_id) if case.reviewer_id else None,
                        "decided_at": case.decided_at.isoformat() if case.decided_at else None,
                        "decided_by": "admin" if case.reviewer_id else "system",
                    },
                )
                events.emit(
                    "verification.images_deleted",
                    {"case_id": str(case.pk), "user_id": str(user.pk)},
                    dedupe_key=f"verification.images_deleted:{case.pk}",
                )
        if purged_any:
            report.users_purged += 1


def purge_kyc_images(*, dry_run: bool = False, now: datetime | None = None) -> PurgeReport:
    now = now or timezone.now()
    report = PurgeReport()
    user_ids = list(
        VerificationCase.objects.filter(
            images_deleted_at__isnull=True, user__status__in=[UserStatus.DEACTIVATED, UserStatus.REJECTED]
        )
        .order_by()
        .values_list("user_id", flat=True)
        .distinct()
    )
    for start in range(0, len(user_ids), BATCH):  # one transaction per user keeps every lock short
        for user_id in user_ids[start : start + BATCH]:
            report.users_checked += 1
            _purge_user(user_id, now, dry_run, report)
    logger.info("kyc.purge_report", dry_run=dry_run, **report.__dict__)
    return report
