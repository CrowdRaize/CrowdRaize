# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T73 .. T78: cross-feature security and contract checks."""

import json
import re
from pathlib import Path

import jsonschema
import pytest
from django.core.management import call_command
from openapi_spec_validator import validate as validate_openapi

from crowdraise.accounts.models import Role, UserStatus
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.jobs.models import Job
from crowdraise.onboarding.accreditation import simulate_webhook
from crowdraise.onboarding.identity.runner import run_checks
from crowdraise.onboarding.models import (
    AccreditationCheck,
    FounderProfile,
    InvestorProfile,
    OnboardingState,
    PersonalDetails,
    VerificationCase,
)
from crowdraise.onboarding.tests.helpers import (
    API,
    api,
    code,
    gateway,
    jpeg,
    llm,
    logs_and_rows,
    pdf_cv,
    upload_doc,
    user_in,
)
from crowdraise.platform import seed

pytestmark = pytest.mark.django_db
REPO = Path(__file__).resolve().parents[5]
PDF = "application/pdf"
UNKNOWN = "11111111-1111-4111-8111-111111111111"


def run_job(job_id):
    from crowdraise.jobs.tasks import run_job as task

    task.apply(args=(str(job_id),))
    return Job.objects.get(pk=job_id)


def test_onbd_t73_other_users_ids_are_404() -> None:
    owner, intruder = user_in(UserStatus.ACTIVE), api(user_in(UserStatus.ACTIVE))
    client = api(owner)
    llm().script("/v1/llm/complete", gateway("Hi"))
    interview_id = client.post(f"{API}/interview", {"message": "hello"}, format="json").json()["interview_id"]
    document = upload_doc(owner, "cv", pdf_cv(), PDF)
    llm().script("/v1/llm/structured", gateway({"suggested_fields": {"headline": "H"}, "interview_complete": False}))
    started = client.post(f"{API}/documents/{document.pk}/cv-map").json()
    run_job(started["job_id"])
    job_id, extraction_id = started["job_id"], started["cv_extraction_id"]
    requests = [
        ("get", f"{API}/interview/{interview_id}"),
        ("post", f"{API}/interview/{interview_id}/finish"),
        ("post", f"{API}/documents/{document.pk}/cv-map"),
        ("get", f"{API}/cv/{extraction_id}"),
        ("post", f"{API}/cv/{extraction_id}/apply"),
        ("get", f"/api/v1/jobs/{job_id}"),
        ("get", f"/api/v1/files/{document.pk}"),
        ("get", f"/api/v1/files/{document.pk}/download"),
        ("post", f"{API}/documents/{document.pk}/complete"),
    ]
    for method, url in requests:
        kwargs = (
            {"data": {"accepted": {"headline": "x"}}, "format": "json"} if method == "post" and "apply" in url else {}
        )
        r = getattr(intruder, method)(url, **kwargs)
        assert r.status_code == 404 and code(r) == "not_found", (method, url, r.status_code)
    for bad_id in ("not-a-uuid", UNKNOWN):  # malformed and unknown ids look the same
        for url in (f"{API}/interview/{bad_id}", f"{API}/cv/{bad_id}"):
            assert client.get(url).status_code == 404
        assert client.post(f"{API}/documents/{bad_id}/cv-map").status_code == 404
    case = VerificationCase.objects.create(user=owner, attempt=1, status="needs_review", id_document_type="state_id")
    for method, url in (
        ("get", f"/api/v1/admin/verifications/{case.pk}"),
        ("get", f"/api/v1/admin/verifications/{case.pk}/documents/selfie"),
        ("post", f"/api/v1/admin/verifications/{case.pk}/decision"),
        ("get", "/api/v1/admin/verifications"),
    ):
        r = getattr(client, method)(url)
        assert r.status_code == 403 and code(r) == "forbidden_role"
        assert api(AdminFactory(permissions=["kyc"])).get(f"/api/v1/admin/verifications/{UNKNOWN}").status_code == 404
    assert code(client.get(f"/api/v1/admin/verifications/{case.pk}")) == "forbidden_role"


def test_onbd_t74_gate() -> None:
    user = user_in(UserStatus.PENDING_ONBOARDING, Role.INVESTOR)
    client = api(user)
    for url in (
        "profile",
        "state",
        "role",
        "eligibility",
        "verification",
        "interview/current",
        "preferences",
        "accreditation",
    ):
        r = client.get(f"{API}/{url}")
        assert r.status_code != 403 or code(r) != "account_not_active", url
    r = client.post(f"{API}/documents", {"kind": "cv", "filename": "cv.pdf", "size": 1000, "mime": PDF}, format="json")
    assert r.status_code == 201
    document = upload_doc(user, "cv", pdf_cv(), PDF)
    llm().script("/v1/llm/structured", gateway({"suggested_fields": {}, "interview_complete": False}))
    started = client.post(f"{API}/documents/{document.pk}/cv-map").json()
    assert client.get(f"/api/v1/jobs/{started['job_id']}").status_code == 200  # their own CV job
    blocked = client.get("/api/v1/startups")
    assert blocked.status_code == 403 and code(blocked) == "account_not_active"
    body = blocked.json()["error"]["details"]
    assert body["status"] == "pending_onboarding" and body["next_step"] == "basics"


def test_onbd_t75_no_personal_data_in_logs_audit_events_or_notifications(
    caplog, settings, set_setting, fake_identity, kyc_admin, drain, django_capture_on_commit_callbacks
) -> None:
    caplog.set_level("DEBUG")
    phone, dob = "+14155550177", "1987-03-21"
    cv_marker, chat_marker, reason_marker = "ZEBRA-CV-MARKER", "ZEBRA-CHAT-MARKER", "ZEBRA-REASON-MARKER"
    set_setting("KYC_AI_ZERO_RETENTION_AGREEMENT", True)
    user = user_in(country="US")
    client = api(user)
    client.patch(f"{API}/profile", {"state": "CA", "phone": phone, "date_of_birth": dob}, format="json")
    llm().script("/v1/llm/complete", gateway(f"Tell me more {chat_marker}"))
    llm().script("/v1/llm/structured", gateway({"suggested_fields": {"headline": "H"}, "interview_complete": False}))
    client.post(f"{API}/interview", {"message": f"About me {chat_marker}"}, format="json")
    document = upload_doc(
        user, "cv", pdf_cv(f"{cv_marker} " + "Experienced founder with payments background. " * 3), PDF
    )
    llm().script("/v1/llm/structured", gateway({"suggested_fields": {"headline": "H"}, "interview_complete": False}))
    run_job(client.post(f"{API}/documents/{document.pk}/cv-map").json()["job_id"])
    User = type(user)
    User.objects.filter(pk=user.pk).update(status=UserStatus.PENDING_VERIFICATION)
    docs = {k: str(upload_doc(user, k, jpeg(), "image/jpeg").pk) for k in ("id_front", "id_back", "selfie")}
    client.post(f"{API}/verification", {"id_document_type": "state_id", **docs}, format="json")
    case = run_checks(str(VerificationCase.objects.get(user=user).pk))
    kyc_admin.post(
        f"/api/v1/admin/verifications/{case.pk}/decision",
        {"decision": "approve", "reason": reason_marker.lower() + " documents match."},
        format="json",
    )
    investor = user_in(UserStatus.ACTIVE, Role.INVESTOR, country="US")
    PersonalDetails.objects.create(user=investor, state="CA")
    investor_client = api(investor)
    investor_client.post(URL_ACCREDITATION, {"method": "income"}, format="json", headers={"Idempotency-Key": "a1"})
    check = AccreditationCheck.objects.get(investor=investor)
    payload, headers = simulate_webhook(check.provider_ref, "verified")
    from rest_framework.test import APIClient

    APIClient().post("/api/v1/webhooks/accreditation", data=payload, content_type="application/json", **headers)
    with django_capture_on_commit_callbacks(execute=True):
        drain()
    blob = logs_and_rows(caplog)
    for secret in (
        phone,
        dob,
        user.email,
        investor.email,
        cv_marker,
        chat_marker,
        settings.ACCREDITATION_WEBHOOK_SECRET,
        headers["HTTP_X_SIGNATURE"],
    ):
        assert secret not in blob, f"{secret!r} leaked"


URL_ACCREDITATION = f"{API}/accreditation"


def test_onbd_t76_ai_task_registry() -> None:
    schemas = REPO / "packages" / "schemas" / "ai"
    tasks = json.loads((schemas / "tasks.v1.json").read_text())
    expected = {
        "onboarding_interview": ("chat", True),
        "onboarding_extract": ("classify", False),
        "onboarding_cv_map": ("chat", False),
    }
    for name, (tier, streaming) in expected.items():
        assert tasks[name]["tier"] == tier and tasks[name]["budget_class"] == "standard", name
        assert tasks[name]["streaming"] is streaming and tasks[name]["advisory_scope"] is None
        assert (REPO / "apps" / "ai" / "prompts" / name / "v1.md").is_file()
    jsonschema.validate(tasks, json.loads((schemas / "tasks.schema.json").read_text()))
    for role in ("founder", "investor", "engineer"):
        schema = json.loads((schemas / f"profile_suggestion.{role}.v1.json").read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.validate(schema["examples"][0], schema)


def test_onbd_t77_openapi() -> None:
    from rest_framework.test import APIClient

    response = APIClient().get("/api/v1/schema?format=json")
    assert response.status_code == 200
    document = json.loads(response.content)
    validate_openapi(document)
    paths = set(document["paths"])
    expected = {
        "/api/v1/onboarding/profile",
        "/api/v1/onboarding/role",
        "/api/v1/onboarding/state",
        "/api/v1/onboarding/steps/{key}/complete",
        "/api/v1/onboarding/steps/cv/skip",
        "/api/v1/onboarding/preferences",
        "/api/v1/onboarding/interview",
        "/api/v1/onboarding/interview/current",
        "/api/v1/onboarding/interview/{interview_id}",
        "/api/v1/onboarding/interview/{interview_id}/finish",
        "/api/v1/onboarding/documents",
        "/api/v1/onboarding/documents/{document_id}/complete",
        "/api/v1/onboarding/documents/{document_id}/cv-map",
        "/api/v1/onboarding/cv/{extraction_id}",
        "/api/v1/onboarding/cv/{extraction_id}/apply",
        "/api/v1/onboarding/eligibility",
        "/api/v1/onboarding/verification",
        "/api/v1/admin/verifications",
        "/api/v1/admin/verifications/{case_id}",
        "/api/v1/admin/verifications/{case_id}/documents/{kind}",
        "/api/v1/admin/verifications/{case_id}/decision",
        "/api/v1/onboarding/accreditation",
        "/api/v1/webhooks/accreditation",
    }
    assert expected <= paths, expected - paths
    text = json.dumps(document)
    for error in (
        "invalid_case_state",
        "conflict_of_interest",
        "accreditation_pending",
        "accreditation_current",
        "accreditation_required",
        "invalid_signature",
        "stale_webhook",
        "country_not_supported",
    ):
        assert error in text, error
    start = document["paths"]["/api/v1/onboarding/accreditation"]["post"]
    assert any(p["name"] == "Idempotency-Key" and p["in"] == "header" for p in start["parameters"])
    assert re.search(r"onboarding_[a-z_]+", text)


def test_onbd_t78_seeders(settings, monkeypatch) -> None:
    monkeypatch.setenv("SEED_PASSWORD", "a-long-password-1")
    settings.ALLOW_SEED = True
    seed.discover()

    def counts():
        return (
            FounderProfile.objects.count() + InvestorProfile.objects.count(),
            OnboardingState.objects.count(),
            VerificationCase.objects.filter(status="approved").count(),
            AccreditationCheck.objects.count(),
        )

    call_command("seed", "--profile", "demo")
    first = counts()
    call_command("seed", "--profile", "demo")
    assert counts() == first
    assert first[1] == 6 and first[2] == 5 and first[3] == 2
    pending = OnboardingState.objects.get(user__email="pending@demo.crowdraise.app")
    assert [s["key"] for s in pending.steps if s["status"] == "completed"] == ["basics"]
    assert pending.completed_at is None
    from crowdraise.onboarding import profiles

    pending_user = pending.user
    assert profiles.get_profile(pending_user).completeness_pct < 100
    assert not VerificationCase.objects.filter(user=pending_user).exists()
