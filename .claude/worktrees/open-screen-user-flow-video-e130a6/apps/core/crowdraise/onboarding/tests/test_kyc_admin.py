# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T48 .. T59 (ONBD-F07): the admin verification console."""

import datetime
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import time_machine
from django.db import connection
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.notifications.models import Notification
from crowdraise.onboarding import kyc
from crowdraise.onboarding.identity.runner import run_checks
from crowdraise.onboarding.models import CVExtraction, OnboardingState, PersonalDetails, VerificationCase
from crowdraise.onboarding.tests.helpers import API, api, code, details, events_of, jpeg, upload_doc, user_in
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
ADMIN = "/api/v1/admin/verifications"
REASON = "Documents match the profile."


def pending_user(role=Role.FOUNDER):
    user = user_in(UserStatus.PENDING_VERIFICATION, role, country="US")
    PersonalDetails.objects.create(user=user, state="CA", date_of_birth="1990-01-15")
    return user


def make_case(user=None, status="needs_review", queued_days_ago=0, **fields):
    user = user or pending_user()
    docs = {k: upload_doc(user, k, jpeg(), "image/jpeg") for k in ("id_front", "id_back", "selfie")}
    return VerificationCase.objects.create(
        user=user,
        attempt=fields.pop("attempt", 1),
        status=status,
        id_document_type="drivers_licence",
        documents={k: str(d.pk) for k, d in docs.items()},
        image_hashes={str(d.pk): d.sha256 for d in docs.values()},
        checks={
            n: {"result": "uncertain", "score": None}
            for n in ("doc_type", "legibility", "name_match", "dob_match", "face_match")
        },
        check_mode="non_ai",
        queued_at=timezone.now() - datetime.timedelta(days=queued_days_ago),
        **fields,
    )


def decide(client, case, decision="approve", reason=REASON, **extra):
    return client.post(f"{ADMIN}/{case.pk}/decision", {"decision": decision, "reason": reason, **extra}, format="json")


def test_onbd_t48_permissions() -> None:
    case = make_case()
    assert api_client_anonymous().get(ADMIN).status_code == 401
    assert api(user_in()).get(ADMIN).status_code == 403
    no_kyc = api(AdminFactory(permissions=["moderation"])).get(ADMIN)
    assert no_kyc.status_code == 403 and code(no_kyc) == "forbidden_role"
    no_mfa = api(AdminFactory(permissions=["kyc"], enrolled=False)).get(ADMIN)
    assert no_mfa.status_code == 403 and code(no_mfa) == "mfa_required"
    ok = api(AdminFactory(permissions=["kyc"]))
    assert ok.get(ADMIN).status_code == 200 and ok.get(f"{ADMIN}/{case.pk}").status_code == 200
    assert api(user_in()).get(f"{ADMIN}/{case.pk}").status_code == 403


def api_client_anonymous():
    from rest_framework.test import APIClient

    return APIClient()


def test_onbd_t49_queue(kyc_admin, django_assert_max_num_queries) -> None:
    old, mid, new = make_case(queued_days_ago=3), make_case(queued_days_ago=2), make_case(queued_days_ago=1)
    make_case(status="auto_passed", queued_days_ago=0)
    make_case(status="approved", queued_days_ago=9)
    body = kyc_admin.get(ADMIN).json()
    ids = [i["id"] for i in body["results"]]
    assert ids[:3] == [str(old.pk), str(mid.pk), str(new.pk)] and len(ids) == 4  # oldest first, approved excluded
    item = body["results"][0]
    assert set(item) >= {
        "id",
        "user",
        "status",
        "attempt",
        "id_document_type",
        "check_mode",
        "confidence",
        "checks_summary",
        "queued_at",
        "created_at",
        "business_days_waiting",
    }
    assert set(item["user"]) == {"id", "full_name", "role", "country", "state"}
    assert item["checks_summary"] == {"pass": 0, "fail": 0, "uncertain": 5}
    only_approved = kyc_admin.get(f"{ADMIN}?status=approved").json()["results"]
    assert len(only_approved) == 1 and only_approved[0]["status"] == "approved"
    both = kyc_admin.get(f"{ADMIN}?status=approved,needs_review").json()["results"]
    assert {i["status"] for i in both} == {"approved", "needs_review"}
    bad = kyc_admin.get(f"{ADMIN}?status=bogus")
    assert bad.status_code == 400 and code(bad) == "validation_error"
    page = kyc_admin.get(f"{ADMIN}?limit=2").json()
    assert len(page["results"]) == 2 and page["next_cursor"]
    nxt = kyc_admin.get(f"{ADMIN}?limit=2&cursor={page['next_cursor']}").json()
    assert not {i["id"] for i in nxt["results"]} & {i["id"] for i in page["results"]}
    with django_assert_max_num_queries(8):  # two for the page, the rest is the admin's own session checks
        kyc_admin.get(ADMIN)


def test_onbd_t50_case_detail(kyc_admin) -> None:
    user = pending_user()
    first = make_case(user, status="rejected", attempt=1, reason="Blurry.")
    second = make_case(user, attempt=2)
    CVExtraction.objects.create(
        user=user,
        document=upload_doc(
            user, "cv", __import__("crowdraise.onboarding.tests.helpers", fromlist=["x"]).pdf_cv(), "application/pdf"
        ),
        role="founder",
        status="applied",
        raw_text="SECRET CV TEXT",
        accepted_fields={"headline": "x"},
    )
    body = kyc_admin.get(f"{ADMIN}/{second.pk}").json()
    assert body["threshold"] == "0.85" and body["applicant"]["date_of_birth"] == "1990-01-15"
    assert "phone" not in body["applicant"]["profile"] and body["applicant"]["id"] == str(user.pk)
    assert [h["id"] for h in body["history"]] == [str(first.pk)] and body["history"][0]["reason"] == "Blurry."
    assert body["cv"] == {"latest_extraction_status": "applied", "applied_fields": ["headline"]}
    assert "SECRET CV TEXT" not in str(body) and "raw_text" not in str(body)
    assert set(body["documents"]) == {"id_front", "id_back", "selfie"}
    assert kyc_admin.get(f"{ADMIN}/not-a-uuid").status_code == 404


def test_onbd_t51_document_viewing(kyc_admin) -> None:
    case = make_case()
    r = kyc_admin.get(f"{ADMIN}/{case.pk}/documents/id_front")
    assert r.status_code == 200
    seconds = (
        datetime.datetime.fromisoformat(r.json()["expires_at"].replace("Z", "+00:00")) - timezone.now()
    ).total_seconds()
    assert 0 < seconds <= 300
    fetched = (
        httpx.get(r.json()["url"].replace("http://minio:9000", "http://localhost:9000"), timeout=30)
        if "minio:" in r.json()["url"]
        else httpx.get(r.json()["url"], timeout=30)
    )
    assert fetched.status_code == 200 and fetched.content[:2] == b"\xff\xd8"
    kyc_admin.get(f"{ADMIN}/{case.pk}/documents/selfie")
    rows = AuditLog.objects.filter(action="verification.document_viewed").order_by("seq")
    assert (
        rows.count() == 2
        and rows[0].data["kind"] == "id_front"
        and set(rows[0].data) == {"case_id", "kind", "document_id"}
    )
    assert kyc_admin.get(f"{ADMIN}/{case.pk}/documents/passport").status_code == 404
    document_id = case.documents["id_front"]
    generic = kyc_admin.get(f"/api/v1/files/{document_id}/download")
    assert generic.status_code == 200  # the access rule lets a KYC admin through; this endpoint does not use it
    assert AuditLog.objects.filter(action="verification.document_viewed").count() == 2
    other = api(AdminFactory(permissions=["moderation"]))
    assert other.get(f"/api/v1/files/{document_id}/download").status_code == 404
    assert api(user_in()).get(f"/api/v1/files/{document_id}/download").status_code == 404
    VerificationCase.objects.filter(pk=case.pk).update(images_deleted_at=timezone.now())
    gone = kyc_admin.get(f"{ADMIN}/{case.pk}/documents/id_front")
    assert gone.status_code == 410 and code(gone) == "images_deleted"


def test_onbd_t52_approve(kyc_admin, drain, mailbox, django_capture_on_commit_callbacks) -> None:
    case = make_case()
    user = case.user
    client = api(user)
    assert client.get(f"{API}/eligibility").status_code == 200
    r = decide(kyc_admin, case)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    user.refresh_from_db()
    case.refresh_from_db()
    assert user.status == UserStatus.ACTIVE and case.status == "approved" and case.reviewer_id and case.decided_at
    assert events_of("verification.approved")[0]["case_id"] == str(case.pk)
    with django_capture_on_commit_callbacks(execute=True):
        drain()
    note = Notification.objects.get(user=user, type="verification.approved")
    assert note.path == "/onboarding/status" and mailbox.to(user.email)
    row = AuditLog.objects.get(action="verification.decided")
    assert row.data["after"] == {"status": "approved", "decision": "approve"}
    assert row.data["before"] == {"status": "needs_review"} and row.data["reason"] == REASON
    assert api(user).get("/api/v1/auth/me").json()["status"] == "active"


def test_onbd_t53_reject(kyc_admin, drain, mailbox, django_capture_on_commit_callbacks) -> None:
    case = make_case()
    for bad in ("short", "x" * 501):
        r = decide(kyc_admin, case, "reject", bad)
        assert r.status_code == 400 and "reason" in details(r)["fields"]
    r = decide(kyc_admin, case, "reject", "The photo is unreadable.")
    assert r.status_code == 200
    user = case.user
    user.refresh_from_db()
    assert user.status == UserStatus.REJECTED
    identity = next(s for s in OnboardingState.objects.get(user=user).steps if s["key"] == "identity")
    assert identity["status"] == "pending"
    assert api(user).get(f"{API}/verification").json()["reason"] == "The photo is unreadable."
    with django_capture_on_commit_callbacks(execute=True):
        drain()
    assert "The photo is unreadable." in Notification.objects.get(user=user, type="verification.rejected").body
    assert mailbox.to(user.email)


def test_onbd_t54_request_document(kyc_admin, drain, fake_identity) -> None:
    case = make_case()
    for kinds in ([], ["nope"], ["id_front", "id_back", "selfie", "selfie2"], None):
        extra = {} if kinds is None else {"kinds": kinds}
        assert decide(kyc_admin, case, "request_document", "Please retake the selfie.", **extra).status_code == 400
    assert decide(kyc_admin, case, "request_document", "Please retake the selfie.", kinds=["selfie"]).status_code == 200
    user = case.user
    user.refresh_from_db()
    case.refresh_from_db()
    assert case.status == "document_requested" and user.status == UserStatus.PENDING_VERIFICATION
    drain()
    assert Notification.objects.get(user=user, type="verification.document_requested").path == "/onboarding/identity"
    client = api(user)
    new = str(upload_doc(user, "selfie", jpeg(1300, 900), "image/jpeg").pk)
    assert client.post(f"{API}/verification", {"selfie": new}, format="json").status_code == 200
    case.refresh_from_db()
    assert case.status == "submitted" and case.queued_at is None
    again = run_checks(str(case.pk))
    assert again.status == "needs_review" and again.queued_at is not None
    assert [i["id"] for i in kyc_admin.get(ADMIN).json()["results"]] == [str(case.pk)]  # back in the queue


@pytest.mark.parametrize("status", ["submitted", "approved", "rejected"])
def test_onbd_t55_wrong_state(kyc_admin, status) -> None:
    case = make_case(status=status)
    r = decide(kyc_admin, case)
    assert r.status_code == 409 and code(r) == "invalid_case_state"
    case.refresh_from_db()
    assert case.status == status


@pytest.mark.django_db(transaction=True)
def test_onbd_t55_two_admins_at_once() -> None:
    case = make_case()
    admins = [api(AdminFactory(permissions=["kyc"])), api(AdminFactory(permissions=["kyc"]))]

    def go(client):
        try:
            return decide(client, case).status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(go, admins))
    assert statuses == [200, 409]
    assert len(events_of("user.status_changed")) == 1
    assert User.objects.get(pk=case.user_id).status == UserStatus.ACTIVE


def test_onbd_t56_conflict_of_interest() -> None:
    admin = AdminFactory(permissions=["kyc"])
    case = make_case(user=admin)  # the applicant is the admin themself
    client = api(admin)  # one sign-in: an authenticator code works once
    r = decide(client, case)
    assert r.status_code == 403 and code(r) == "conflict_of_interest"
    other_case = make_case()
    kyc.register_conflict_checker(lambda a, u: True)
    try:
        r = decide(client, other_case)
        assert r.status_code == 403 and code(r) == "conflict_of_interest"
    finally:
        kyc._conflict_checkers.clear()
    for c in (case, other_case):
        c.refresh_from_db()
        assert c.status == "needs_review" and c.reviewer_id is None
    assert events_of("verification.approved") == []


def test_onbd_t57_auto_approve_flag(settings, fake_identity, set_setting) -> None:
    set_setting("KYC_AI_ZERO_RETENTION_AGREEMENT", True)
    off = make_case(status="submitted")
    assert run_checks(str(off.pk)).status == "auto_passed"  # flag off: stays in the queue
    settings.VERIFICATION_AUTO_APPROVE = True
    on = make_case(status="submitted")
    approved = run_checks(str(on.pk))
    approved.refresh_from_db()
    assert approved.status == "approved" and approved.reviewer_id is None
    assert AuditLog.objects.filter(action="verification.decided", actor_id__isnull=True).count() == 1
    from crowdraise.onboarding.identity import CheckOutcome, CheckResult

    names = ("doc_type", "legibility", "name_match", "dob_match", "face_match")
    fake_identity.script(CheckResult({n: CheckOutcome("uncertain", 0.9) for n in names}))
    review = make_case(status="submitted")
    assert run_checks(str(review.pk)).status == "needs_review"  # never auto-approved


def test_onbd_t58_three_business_day_notice(drain) -> None:
    case = make_case(status="needs_review")
    monday = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=datetime.UTC)
    VerificationCase.objects.filter(pk=case.pk).update(queued_at=monday)
    thu_early = datetime.datetime(2026, 12, 10, 8, 0, tzinfo=datetime.UTC)
    assert kyc.notify_pending_reviews(thu_early) == 0
    thu_late = datetime.datetime(2026, 12, 10, 10, 0, tzinfo=datetime.UTC)
    assert kyc.notify_pending_reviews(thu_late) == 1
    assert kyc.notify_pending_reviews(thu_late) == 0
    drain()
    assert Notification.objects.filter(type="verification.review_pending").count() == 1
    # weekend days are not counted: queued Friday 09:00, Monday 10:00 is only one business day
    friday = make_case(status="needs_review")
    VerificationCase.objects.filter(pk=friday.pk).update(
        queued_at=datetime.datetime(2026, 12, 11, 9, 0, tzinfo=datetime.UTC)
    )
    assert kyc.notify_pending_reviews(datetime.datetime(2026, 12, 14, 10, 0, tzinfo=datetime.UTC)) == 0
    assert kyc.notify_pending_reviews(datetime.datetime(2026, 12, 17, 10, 0, tzinfo=datetime.UTC)) == 1
    # a re-queued case gets a new window
    VerificationCase.objects.filter(pk=case.pk).update(
        queued_at=datetime.datetime(2026, 12, 17, 9, 0, tzinfo=datetime.UTC), pending_notice_sent_at=None
    )
    assert kyc.notify_pending_reviews(datetime.datetime(2026, 12, 18, 9, 0, tzinfo=datetime.UTC)) == 0
    assert kyc.notify_pending_reviews(datetime.datetime(2026, 12, 22, 10, 0, tzinfo=datetime.UTC)) == 1
    from crowdraise.notifications import catalog

    assert "verification.review_pending" in catalog.CATALOG


def test_onbd_t59_queue_count(kyc_admin) -> None:
    for status in ("needs_review", "auto_passed", "needs_review", "approved", "rejected", "submitted"):
        make_case(status=status)
    assert kyc.open_queue_count() == 3 == len(kyc_admin.get(ADMIN).json()["results"])
    assert DomainError and time_machine
