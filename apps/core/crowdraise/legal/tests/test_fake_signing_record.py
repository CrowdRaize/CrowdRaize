# mypy: ignore-errors
# ruff: noqa: S101
"""Signing with the local provider, and the permanent record it leaves (LEGAL-T71 to T91)."""

import io
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
import time_machine
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.test import RequestFactory
from django.utils import timezone
from pypdf import PdfReader

from crowdraise.audit.models import AuditLog
from crowdraise.legal import drafts, fake_esign, signing, tasks
from crowdraise.legal.documents import digest
from crowdraise.legal.models import DealRecord, ESignEnvelope
from crowdraise.legal.tests.helpers import API, BRIEFING, CLEAN, api, assert_error
from crowdraise.onboarding.models import AccreditationCheck
from crowdraise.platform.providers.errors import ProviderNotConfigured

pytestmark = pytest.mark.django_db


@pytest.fixture
def ready(ai: Any, worker: Any, contract: Any, settings: Any, monkeypatch: Any) -> Any:
    """A contract both parties approved, with the local signing provider switched on."""
    settings.DEBUG, settings.ENV = True, "development"
    settings.BOLDSIGN_ENVIRONMENT, settings.PAYMENTS_PROVIDER_MODE = "fake", "fake"
    settings.FRONTEND_BASE_URL, settings.BOLDSIGN_RETURN_ORIGIN = "http://localhost:5173", ""
    monkeypatch.setattr(tasks.finalize, "delay", lambda *args: None)
    monkeypatch.setattr(tasks.finalize, "apply_async", lambda *args, **kwargs: None)
    ai.on("contract_review", CLEAN).on("legal_briefing", BRIEFING)
    now = timezone.now()
    AccreditationCheck.objects.create(
        investor=contract.investor, provider="fake", method="income", status="verified",
        started_at=now, verified_at=now, expires_at=now + timedelta(days=30),
    )  # fmt: skip
    version = drafts.create_draft(contract.founder, contract.pk)
    worker.run()
    for user in (contract.founder, contract.investor):
        drafts.decide(user, contract.pk, version.number, version.pdf_sha256)
    signing.send(contract.founder, contract.pk)
    contract.refresh_from_db()
    return contract


def back(contract: Any) -> str:
    return f"http://localhost:5173/contracts/{contract.pk}"


def visit(user: Any, contract: Any, action: str | None = None) -> Any:
    token = signing.signing_link(user, contract.pk, back(contract)).rsplit("/", 1)[1]
    factory = RequestFactory()
    request = factory.get("/") if action is None else factory.post("/", {"action": action})
    return fake_esign.signing_page(request, token)


def finish(contract: Any) -> ESignEnvelope:
    for user in (contract.founder, contract.investor):
        response = visit(user, contract, "sign")
        assert response.status_code == 302 and response["Location"] == back(contract)
    envelope = ESignEnvelope.objects.get(contract=contract)
    for _ in range(2):  # store the signed file, then complete
        tasks.finalize.run(str(envelope.pk))
    envelope.refresh_from_db()
    contract.refresh_from_db()
    return envelope


def record_of(user: Any, contract: Any) -> Any:
    return api(user).get(f"{API}/contracts/{contract.pk}/record")


def test_legal_t82_t88_both_sign_and_a_record_is_made(ready, outsider, contracts_admin, files) -> None:
    assert_error(record_of(ready.founder, ready), 404, "not_found")
    page = visit(ready.founder, ready)
    assert page.status_code == 200 and b"no legal effect" in page.content
    envelope = finish(ready)
    assert ready.status == "AWAITING_FUNDING" and envelope.status == "completed"
    signed = files[envelope.signed_document_id]
    assert "FAKE E-SIGNATURE CERTIFICATE" in PdfReader(io.BytesIO(signed)).pages[-1].extract_text()
    record = DealRecord.objects.get()
    assert record.summary_snapshot == ready.terms_snapshot and len(record.signature_record_ids) == 2
    for user in (ready.founder, ready.investor, contracts_admin):
        body = record_of(user, ready).json()
        assert body["immutable"] is True and body["signed_pdf_sha256"] == digest(signed)
        assert body["contract_version_sha256"] == envelope.version.sha256
        assert {row["party"] for row in body["signatures"]} == {"founder", "investor"}
        assert "@" not in str(body["signatures"])
    assert_error(record_of(outsider, ready), 404, "not_found")
    tasks.finalize.run(str(envelope.pk))
    assert DealRecord.objects.count() == 1


def test_legal_t54_t90_pdf_versions_and_signed_copy(ready, contracts_admin, outsider) -> None:
    url = f"{API}/contracts/{ready.pk}/pdf"
    assert_error(api(ready.founder).get(f"{url}?signed=true"), 404, "not_found")
    assert_error(api(ready.founder).get(f"{url}?signed=perhaps"), 400, "validation_error")
    assert_error(api(ready.founder).get(f"{url}?version=9"), 404, "not_found")
    assert_error(api(outsider).get(url), 404, "not_found")
    assert api(contracts_admin).get(f"{url}?version=1").json()["version"] == 1
    envelope = finish(ready)
    body = api(ready.investor).get(f"{url}?signed=true").json()
    assert body["signed"] is True and body["sha256"] == envelope.signed_document.sha256


def test_legal_t89_record_cannot_change(ready) -> None:
    finish(ready)
    record = DealRecord.objects.get()
    with pytest.raises(ValueError, match="immutable"):
        record.save()
    for sql in ("UPDATE legal_dealrecord SET envelope_id = 'x'", "DELETE FROM legal_dealrecord"):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


def test_legal_t90_verifier(ready, files) -> None:
    envelope = finish(ready)
    out = io.StringIO()
    call_command("verify_deal_records", stdout=out)
    assert "ok: 1" in out.getvalue()
    files[envelope.signed_document_id] = b"%PDF-changed"
    with pytest.raises(CommandError):
        call_command("verify_deal_records", "--contract", str(ready.pk), stdout=out)
    assert f"MISMATCH: {ready.pk}" in out.getvalue()
    assert AuditLog.objects.filter(action="legal.deal_record_mismatch").count() == 1


def test_legal_t91_no_completion_without_a_record(ready, monkeypatch) -> None:
    monkeypatch.setattr(tasks.records, "create_for", lambda *args: (_ for _ in ()).throw(RuntimeError("no record")))
    with pytest.raises(RuntimeError):
        finish(ready)
    ready.refresh_from_db()
    assert ready.status == "PENDING_SIGNATURES" and not DealRecord.objects.exists()


def test_legal_t84_decline(ready) -> None:
    assert visit(ready.investor, ready, "decline").status_code == 302
    ready.refresh_from_db()
    assert ready.status == "TERMINATED" and not DealRecord.objects.exists()


def test_legal_t87_page_is_local_and_links_expire(ready, settings) -> None:
    token = signing.signing_link(ready.founder, ready.pk, back(ready)).rsplit("/", 1)[1]
    with time_machine.travel(timezone.now() + timedelta(minutes=11)):
        assert fake_esign.signing_page(RequestFactory().get("/"), token).status_code == 410
    assert fake_esign.signing_page(RequestFactory().get("/"), str(uuid4())).status_code == 410
    for name, value in (("DEBUG", False), ("ENV", "production"), ("PAYMENTS_PROVIDER_MODE", "real")):
        before = getattr(settings, name)
        setattr(settings, name, value)
        with pytest.raises(fake_esign.Http404):
            fake_esign.signing_page(RequestFactory().get("/"), token)
        with pytest.raises(ProviderNotConfigured):
            signing.configured("fake")
        setattr(settings, name, before)
    with pytest.raises(signing.DomainError):
        signing.validate_return_url("http://evil.example/contracts", ready.pk)
