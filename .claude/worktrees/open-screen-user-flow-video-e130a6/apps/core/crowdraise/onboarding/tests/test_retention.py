# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T62 .. T65 (ONBD-F12): KYC image retention and deletion."""

import io
from datetime import timedelta
from unittest import mock

import pytest
from botocore.exceptions import ClientError
from django.core.management import call_command
from django.utils import timezone

from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.files import s3, storage
from crowdraise.files.models import Document
from crowdraise.onboarding import retention
from crowdraise.onboarding.models import VerificationCase
from crowdraise.onboarding.tests.helpers import api, code, events_of, jpeg, upload_doc, user_in

pytestmark = pytest.mark.django_db


def case_with_images(user, status="approved", decided_days_ago=0, attempt=1):
    docs = {k: upload_doc(user, k, jpeg(), "image/jpeg") for k in ("id_front", "id_back", "selfie")}
    return VerificationCase.objects.create(
        user=user,
        attempt=attempt,
        status=status,
        id_document_type="state_id",
        documents={k: str(d.pk) for k, d in docs.items()},
        image_hashes={str(d.pk): d.sha256 for d in docs.values()},
        decided_at=timezone.now() - timedelta(days=decided_days_ago),
    ), docs


def deactivated(days_ago):
    return user_in(UserStatus.DEACTIVATED, deleted_at=timezone.now() - timedelta(days=days_ago))


def exists(document):
    try:
        s3._client().head_object(Bucket=s3.bucket(), Key=document.s3_key)
        return True
    except ClientError:
        return False


def purged(case):
    return VerificationCase.objects.get(pk=case.pk).images_deleted_at is not None


def test_onbd_t62_purge_time(set_setting) -> None:
    early, late = deactivated(89), deactivated(91)
    early_case, _ = case_with_images(early)
    late_case, _ = case_with_images(late)
    retention.purge_kyc_images()
    assert not purged(early_case) and purged(late_case)
    rejected_early, rejected_late = user_in(UserStatus.REJECTED), user_in(UserStatus.REJECTED)
    c1, _ = case_with_images(rejected_early, status="rejected", decided_days_ago=179)
    c2, _ = case_with_images(rejected_late, status="rejected", decided_days_ago=181)
    retention.purge_kyc_images()
    assert not purged(c1) and purged(c2)
    set_setting("KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE", 60)  # a shorter period changes the next run
    retention.purge_kyc_images()
    assert purged(early_case) and purged(c1)  # 89 days after closure is now past the 60-day mark


def test_onbd_t63_never_purges_the_wrong_accounts(monkeypatch) -> None:
    kept = []
    for status in (UserStatus.ACTIVE, UserStatus.PENDING_VERIFICATION, UserStatus.PENDING_ONBOARDING):
        case, _ = case_with_images(user_in(status), decided_days_ago=400)
        kept.append(case)
    suspended = user_in(UserStatus.SUSPENDED, deleted_at=timezone.now() - timedelta(days=400))
    kept.append(case_with_images(suspended, decided_days_ago=400)[0])
    resubmitted = user_in(UserStatus.REJECTED)
    case_with_images(resubmitted, status="rejected", decided_days_ago=400, attempt=1)
    kept.append(case_with_images(resubmitted, status="needs_review", decided_days_ago=1, attempt=2)[0])
    reactivated = deactivated(200)
    reactivated_case, _ = case_with_images(reactivated)
    original = retention._purge_user

    def flip_then_purge(user_id, now, dry_run, report):
        User.objects.filter(pk=user_id).update(status=UserStatus.ACTIVE)  # reactivated after the selection
        original(user_id, now, dry_run, report)

    monkeypatch.setattr(retention, "_purge_user", flip_then_purge)
    report = retention.purge_kyc_images()
    assert report.documents_deleted == 0
    assert not any(purged(c) for c in [*kept, reactivated_case])
    old = VerificationCase.objects.filter(user=resubmitted, attempt=1).first()
    assert old.images_deleted_at is None


def test_onbd_t64_purge_effects() -> None:
    user = deactivated(100)
    case, docs = case_with_images(user)
    extra = upload_doc(user, "selfie", jpeg(), "image/jpeg")
    case.superseded_documents = [str(extra.pk)]
    case.image_hashes[str(extra.pk)] = extra.sha256
    case.save()
    retention.purge_kyc_images()
    assert not any(exists(d) for d in (*docs.values(), extra))
    case.refresh_from_db()
    assert case.images_deleted_at is not None
    for document in (*docs.values(), extra):
        row = Document.objects.get(pk=document.pk)
        assert row.deleted_at is not None
    rows = AuditLog.objects.filter(action="verification.images_deleted", target_id=str(case.pk))
    assert rows.count() == 1
    data = rows[0].data
    assert set(data["document_hashes"]) == {str(d.pk) for d in (*docs.values(), extra)} and data["result"] == "approved"
    assert_no_pii(data)
    assert user.email not in str(data) and user.full_name not in str(data)
    assert audit.verify().valid
    assert len(events_of("verification.images_deleted")) == 1
    admin = api(__import__("crowdraise.auth.tests.factories", fromlist=["x"]).AdminFactory(permissions=["kyc"]))
    gone = admin.get(f"/api/v1/admin/verifications/{case.pk}/documents/selfie")
    assert gone.status_code == 410 and code(gone) == "images_deleted"
    owner = api(user_in(UserStatus.ACTIVE))
    assert owner.get(f"/api/v1/files/{docs['selfie'].pk}/download").status_code == 404  # no URL for a deleted file
    assert UserFactory  # imported for the batch test below


def test_onbd_t65_idempotency_dry_run_and_failures(monkeypatch) -> None:
    user = deactivated(100)
    case, docs = case_with_images(user)
    out = io.StringIO()
    call_command("purge_kyc_images", "--dry-run", stdout=out)
    assert all(exists(d) for d in docs.values()) and not purged(case)
    assert not AuditLog.objects.filter(action="verification.images_deleted").exists()
    real_delete = storage.delete
    first = {"left": 1}

    def flaky(document):
        if first["left"]:
            first["left"] -= 1
            raise RuntimeError("storage down")
        return real_delete(document)

    monkeypatch.setattr(storage, "delete", flaky)
    report = retention.purge_kyc_images()
    assert report.errors == 1 and not purged(case)  # one failure leaves the case undeleted
    monkeypatch.setattr(storage, "delete", real_delete)
    again = retention.purge_kyc_images()
    assert again.errors == 0 and purged(case)  # the next run retries (and the deleted ones count as deleted)
    noop = retention.purge_kyc_images()
    assert noop.users_checked == 0 and noop.documents_deleted == 0
    gone_user = deactivated(100)
    gone_case, gone_docs = case_with_images(gone_user)
    s3._client().delete_object(Bucket=s3.bucket(), Key=gone_docs["selfie"].s3_key)  # already missing
    assert retention.purge_kyc_images().errors == 0 and purged(gone_case)


def test_onbd_t65_batch_of_250_users() -> None:
    users = [
        UserFactory(status=UserStatus.DEACTIVATED, deleted_at=timezone.now() - timedelta(days=200)) for _ in range(250)
    ]
    VerificationCase.objects.bulk_create(
        [
            VerificationCase(
                user=u, attempt=1, status="approved", id_document_type="state_id", decided_at=timezone.now()
            )
            for u in users
        ]
    )
    report = retention.purge_kyc_images()
    assert report.users_checked == 250 and report.users_purged == 250 and report.errors == 0
    assert VerificationCase.objects.filter(images_deleted_at__isnull=False).count() == 250
    assert mock
