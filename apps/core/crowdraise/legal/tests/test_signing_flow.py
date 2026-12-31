import hashlib
import hmac
import json
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise.contracts import services
from crowdraise.contracts.tests.helpers import agreed_deal
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.jobs.models import Job
from crowdraise.legal import drafts, review, signing, tasks
from crowdraise.legal.documents import digest
from crowdraise.legal.models import ContractTemplate, ESignEnvelope
from crowdraise.onboarding.models import AccreditationCheck
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db(transaction=True)


def test_two_approvals_and_verified_completion_gate_funding(monkeypatch: Any, settings: Any) -> None:
    settings.BOLDSIGN_ENVIRONMENT = "sandbox"
    settings.BOLDSIGN_WEBHOOK_SECRET = "test-secret"
    deal = agreed_deal()
    founder, investor = deal.founder, deal.investor
    founder.email = "founder@boldsign.dev"
    founder.save(update_fields=["email"])
    investor.email = "investor@boldsign.dev"
    investor.save(update_fields=["email"])
    contract = services.create_from_deal(deal, actor=founder)
    now = timezone.now()
    AccreditationCheck.objects.create(
        investor=investor,
        provider="fake",
        method="income",
        status="verified",
        started_at=now,
        verified_at=now,
        expires_at=now + timedelta(days=30),
    )
    stored: dict[UUID, bytes] = {}

    def store(owner: Any, kind: str, filename: str, data: bytes, mime: str) -> Document:
        row = Document.objects.create(
            owner=owner,
            kind=kind,
            filename=filename,
            s3_key=f"tests/{kind}/{filename}",
            mime=mime,
            size=len(data),
            sha256=digest(data),
            upload_status=Document.UploadStatus.UPLOADED,
            scan_status=Document.ScanStatus.CLEAN,
        )
        stored[row.pk] = data
        return row

    monkeypatch.setattr(storage, "put_bytes", store)
    monkeypatch.setattr(storage, "read_bytes", lambda document: stored[document.pk])
    evidence = store(founder, "template_approval", "test.pdf", b"%PDF-fixture", "application/pdf")
    body = "Sandbox fixture. Investment amount: {{investment_amount}}."
    ContractTemplate.objects.create(
        key="fixture",
        version=1,
        status="approved",
        title="Fixture only",
        instrument=contract.terms_snapshot["instrument"],
        body=body,
        text_hash=digest(body.encode()),
        counsel_name="Test",
        counsel_firm="Test",
        approved_at=now.date(),
        approval_document=evidence,
        approved_by=founder,
    )

    class Provider:
        def send(self, reference: str, title: str, pdf: bytes, signers: list[tuple[str, str]]) -> str:
            assert pdf.startswith(b"%PDF-")
            assert [email for _, email in signers] == [founder.email, investor.email]
            return "provider-document"

        def download(self, document_id: str) -> bytes:
            assert document_id == "provider-document"
            return b"%PDF-signed-fixture"

    monkeypatch.setattr(signing, "configured", lambda environment: Provider())
    monkeypatch.setattr(tasks.finalize, "delay", lambda *args: None)
    monkeypatch.setattr(tasks.finalize, "apply_async", lambda *args, **kwargs: None)
    version = drafts.create_draft(founder, contract.pk)
    drafts.decide(founder, contract.pk, version.number, version.pdf_sha256)
    with pytest.raises(DomainError, match="Both parties"):
        signing.send(founder, contract.pk)
    drafts.decide(investor, contract.pk, version.number, version.pdf_sha256)
    review.run(Job.objects.get(kind="legal.review_version", target_id=version.pk))
    sent, envelope = signing.send(founder, contract.pk)
    assert sent.status == "PENDING_SIGNATURES"

    timestamp = str(int(now.timestamp()))
    raw = json.dumps(
        {
            "event": {"id": "completion-1", "created": int(timestamp), "eventType": "Completed", "environment": "Test"},
            "data": {"documentId": envelope.document_id},
        }
    ).encode()
    mac = hmac.new(b"test-secret", timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    client = APIClient()
    path = "/api/v1/webhooks/esign"
    assert client.post(path, raw, content_type="application/json").status_code == 401
    signature = f"t={timestamp},s0={mac}"
    for expected in ("processed", "duplicate"):
        response = client.post(path, raw, content_type="application/json", HTTP_X_BOLDSIGN_SIGNATURE=signature)
        assert response.status_code == 200
        assert response.json() == {"status": expected}
    contract.refresh_from_db()
    assert contract.status == "PENDING_SIGNATURES"
    tasks.finalize.run(str(envelope.pk))
    tasks.finalize.run(str(envelope.pk))
    contract.refresh_from_db()
    envelope.refresh_from_db()
    assert envelope.status == ESignEnvelope.Status.COMPLETED
    assert envelope.signed_document is not None
    assert envelope.signed_document.sha256 == digest(b"%PDF-signed-fixture")
    assert contract.status == "AWAITING_FUNDING"
