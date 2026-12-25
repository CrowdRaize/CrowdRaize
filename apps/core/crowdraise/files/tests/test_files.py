import io
import socket
import zipfile
from collections.abc import Callable
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from django.conf import settings
from rest_framework.test import APIClient

from crowdraise.accounts.models import User
from crowdraise.events.models import OutboxEvent
from crowdraise.files import policy, s3, services, storage
from crowdraise.files.models import Document
from crowdraise.files.scanners import EICAR, ClamAVScanner, FakeScanner, MalwareScanner
from crowdraise.files.tasks import scan_document
from crowdraise.files.tests.conftest import PDF, PNG, as_user
from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError, testing

pytestmark = pytest.mark.django_db

MB = 1_048_576
CommitRunner = Callable[..., Any]


def presign(api: APIClient, **overrides: Any) -> Any:
    body = {"kind": "cv", "filename": "cv.pdf", "size": len(PDF), "mime": "application/pdf", **overrides}
    return api.post("/api/v1/files/presign", body, format="json")


def upload(api: APIClient, data: bytes, **overrides: Any) -> str:
    response = presign(api, size=len(data), **overrides)
    assert response.status_code == 201, response.content
    body = response.json()
    sent = httpx.post(
        body["upload_url"],
        data=body["fields"],
        files={"file": ("x", data, body["fields"]["Content-Type"])},
        timeout=30,
    )
    assert sent.status_code in (200, 204), sent.text
    return str(body["document_id"])


def complete(api: APIClient, document_id: str, run_commit: CommitRunner | None = None) -> Any:
    if run_commit is None:
        return api.post(f"/api/v1/files/{document_id}/complete")
    with run_commit(execute=True):
        return api.post(f"/api/v1/files/{document_id}/complete")


def events(kind: str) -> list[OutboxEvent]:
    return list(OutboxEvent.objects.filter(type=kind))


def test_plat_f12_t01_presign_ok(api: APIClient, owner: User) -> None:
    response = presign(api)
    assert response.status_code == 201
    body = response.json()
    document = Document.objects.get(pk=body["document_id"])
    assert document.s3_key == f"documents/cv/{owner.pk}/{document.pk}"
    assert body["fields"]["key"] == document.s3_key
    assert body["fields"]["Content-Type"] == "application/pdf"
    assert body["upload_url"].startswith("http")
    assert body["expires_at"]
    assert document.upload_status == "presigned" and document.scan_status == "pending"


def test_plat_f12_t02_too_large(api: APIClient) -> None:
    response = presign(api, size=10 * MB + 1)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "file_too_large" and error["details"]["max_bytes"] == 10485760
    assert Document.objects.count() == 0


def test_plat_f12_t03_type_not_allowed(api: APIClient) -> None:
    response = presign(api, mime="application/x-msdownload", filename="a.exe")
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "file_type_not_allowed"
    assert "application/pdf" in error["details"]["allowed"]


def test_plat_f12_t04_real_upload_and_complete(
    api: APIClient, django_capture_on_commit_callbacks: CommitRunner
) -> None:
    document_id = upload(api, PDF)
    response = complete(api, document_id, django_capture_on_commit_callbacks)
    assert response.status_code == 200
    body = response.json()
    import hashlib

    assert body["sha256"] == hashlib.sha256(PDF).hexdigest()
    assert body["mime"] == "application/pdf" and body["size"] == len(PDF)
    assert body["upload_status"] == "uploaded"
    # The scan was queued on commit and ran eagerly with the fake scanner.
    assert Document.objects.get(pk=document_id).scan_status in ("pending", "clean")


def test_plat_f12_t05_lying_content_type(api: APIClient) -> None:
    document_id = upload(api, PNG, mime="application/pdf")  # declared pdf, PNG bytes
    key = Document.objects.get(pk=document_id).s3_key
    response = complete(api, document_id)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "file_type_not_allowed"
    assert s3.head_size(key) is None
    assert not Document.objects.filter(pk=document_id).exists()


def test_plat_f12_t06_complete_without_upload(api: APIClient) -> None:
    document_id = str(presign(api).json()["document_id"])
    response = complete(api, document_id)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "upload_not_found"
    assert Document.objects.filter(pk=document_id).exists()


def test_plat_f12_t07_complete_twice(api: APIClient) -> None:
    document_id = upload(api, PDF)
    with patch("crowdraise.files.services._schedule_scan") as schedule:
        first = complete(api, document_id)
        second = complete(api, document_id)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert schedule.call_count == 1


def _uploaded(owner: User, data: bytes = PDF, kind: str = "cv", mime: str = "application/pdf") -> Document:
    document_id = uuid4()
    key = f"documents/{kind}/{owner.pk}/{document_id}"
    s3.put(key, data, mime)
    return Document.objects.create(
        id=document_id,
        owner=owner,
        kind=kind,
        filename="cv.pdf",
        s3_key=key,
        declared_mime=mime,
        mime=mime,
        size=len(data),
        upload_status="uploaded",
    )


def test_plat_f12_t08_scan_clean(owner: User) -> None:
    document = _uploaded(owner)
    scan_document.apply(args=(str(document.pk),))
    document.refresh_from_db()
    assert document.scan_status == "clean" and document.scanned_at is not None
    event = events("document.clean")[0]
    assert event.payload == {"document_id": str(document.pk), "kind": "cv", "owner_id": str(owner.pk)}


def test_plat_f12_t09_scan_infected(owner: User, json_logs: list[dict[str, Any]]) -> None:
    document = storage.put_bytes(owner, "other", "x.pdf", b"%PDF-1.4\n" + EICAR, "application/pdf")
    key = document.s3_key
    scan_document.apply(args=(str(document.pk),))
    document.refresh_from_db()
    assert document.scan_status == "infected"
    assert s3.head_size(key) is None
    event = events("document.infected")[0]
    assert event.payload["signature"] == FakeScanner.SIGNATURE
    assert any(r.get("event") == "files.infected" and r.get("level") == "warning" for r in json_logs)


def test_plat_f12_t10_scanner_down(owner: User) -> None:
    class Down(MalwareScanner):
        calls = 0

        def scan(self, stream: Any) -> Any:
            Down.calls += 1
            raise ProviderError("clamav down")

    document = _uploaded(owner)
    with testing.override("malware_scan", Down()):
        result = scan_document.apply(args=(str(document.pk),))
    assert result.successful()
    assert Down.calls == 4  # first try plus three retries
    document.refresh_from_db()
    assert document.scan_status == "error"
    assert len(events("document.scan_failed")) == 1
    assert services.RETRY_COUNTDOWNS == (60, 300, 900)


def test_plat_f12_t11_download_before_clean(api: APIClient, owner: User) -> None:
    document = _uploaded(owner)
    response = api.get(f"/api/v1/files/{document.pk}/download")
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "file_not_ready" and error["details"]["scan_status"] == "pending"


def test_plat_f12_t12_download_clean(api: APIClient, owner: User) -> None:
    document = _uploaded(owner)
    scan_document.apply(args=(str(document.pk),))
    response = api.get(f"/api/v1/files/{document.pk}/download")
    assert response.status_code == 200
    body = response.json()
    fetched = httpx.get(body["url"], timeout=30)
    assert fetched.status_code == 200 and fetched.content == PDF
    assert 'attachment; filename="cv.pdf"' in fetched.headers["content-disposition"]


def test_plat_f12_t13_non_owner_404(api: APIClient, other: User, owner: User) -> None:
    document = _uploaded(owner)
    stranger = as_user(other)
    for suffix in ("", "/download"):
        response = stranger.get(f"/api/v1/files/{document.pk}{suffix}")
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
    assert stranger.post(f"/api/v1/files/{document.pk}/complete").status_code == 404


def test_plat_f12_t14_access_rule(owner: User, other: User) -> None:
    document = _uploaded(owner)
    scan_document.apply(args=(str(document.pk),))
    other_client = as_user(other)
    assert other_client.get(f"/api/v1/files/{document.pk}").status_code == 404
    storage.register_access_rule("cv", lambda user, doc: user.role == "investor")
    assert other_client.get(f"/api/v1/files/{document.pk}").status_code == 200
    assert other_client.get(f"/api/v1/files/{document.pk}/download").status_code == 200
    assert storage.require_clean(document.pk, other).pk == document.pk


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\x\\evil.pdf", "evil.pdf"),
        ('a"b\nc.pdf', "abc.pdf"),
        ("..", "file"),
        ("", "file"),
    ],
)
def test_plat_f12_t15_filename_sanitised(raw: str, expected: str) -> None:
    assert services.sanitize_filename(raw) == expected
    assert len(services.sanitize_filename("a" * 400 + ".pdf")) <= 255


def test_plat_f12_t15b_presign_stores_sanitised(api: APIClient) -> None:
    response = presign(api, filename="../../etc/passwd", mime="application/pdf")
    assert Document.objects.get(pk=response.json()["document_id"]).filename == "passwd"


def test_plat_f12_t16_presign_throttle(api: APIClient) -> None:
    assert [presign(api).status_code for _ in range(20)] == [201] * 20
    assert presign(api).status_code == 429


def test_plat_f12_t17_put_bytes(owner: User) -> None:
    document = storage.put_bytes(owner, "kb_source", "notes.md", b"# Title\nhello\n", "text/markdown")
    assert document.upload_status == "uploaded" and document.mime == "text/markdown"
    assert len(document.sha256) == 64
    scan_document.apply(args=(str(document.pk),))
    document.refresh_from_db()
    assert document.scan_status == "clean"
    assert storage.read_bytes(document) == b"# Title\nhello\n"
    storage.delete(document)
    document.refresh_from_db()
    assert document.deleted_at is not None and s3.head_size(document.s3_key) is None
    with pytest.raises(Exception, match="not ready"):
        storage.read_bytes(document)


def test_plat_f12_t17b_read_bytes_requires_clean(owner: User) -> None:
    document = storage.put_bytes(owner, "other", "a.pdf", PDF, "application/pdf")
    with pytest.raises(Exception, match="not ready"):
        storage.read_bytes(document)


def test_plat_f12_t17c_ooxml_and_text_sniffing(owner: User) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    docx = storage.put_bytes(owner, "cv", "cv.docx", buf.getvalue(), policy.DOCX)
    assert docx.mime == policy.DOCX
    csv = storage.put_bytes(owner, "pnl_attachment", "p.csv", b"a,b\n1,2\n", "text/csv")
    assert csv.mime == "text/csv"
    with pytest.raises(Exception, match="not allowed"):
        storage.put_bytes(owner, "cv", "cv.txt", b"plain text", "text/plain")


def test_plat_f12_t17d_policy_table() -> None:
    from crowdraise.files.policy import POLICIES

    assert {k: v.max_bytes // MB for k, v in POLICIES.items()} == {
        "cv": 10,
        "id_front": 8,
        "id_back": 8,
        "selfie": 8,
        "pnl_attachment": 10,
        "milestone_evidence": 10,
        "kb_source": 20,
        "agent_package": 50,
        "pitch_artifact": 25,
        "template_approval": 10,
        "contract_pdf": 25,
        "signed_contract": 25,
        "other": 10,
    }


def test_plat_f12_t17e_provider_registered() -> None:
    assert providers.modes()["malware_scan"] == "fake"
    assert isinstance(providers.get("malware_scan").__wrapped__, FakeScanner)


def _clamav_up() -> bool:
    try:
        with socket.create_connection((settings.CLAMAV_HOST, settings.CLAMAV_PORT), timeout=1):
            return True
    except OSError:
        return False


@pytest.mark.clamav
@pytest.mark.skipif(not _clamav_up(), reason="ClamAV is not running (docker compose up clamav)")
def test_plat_f12_t18_real_clamav() -> None:
    scanner = ClamAVScanner()
    assert scanner.scan(io.BytesIO(PDF)).status == "clean"
    result = scanner.scan(io.BytesIO(EICAR))
    assert result.status == "infected" and result.signature and "Eicar" in result.signature


def test_plat_f12_t18b_clamav_unreachable(settings: Any) -> None:
    settings.CLAMAV_HOST, settings.CLAMAV_PORT = "127.0.0.1", 1
    with pytest.raises(ProviderError):
        ClamAVScanner().scan(io.BytesIO(b"x"))


def test_plat_f12_t18c_clamav_reply_parsing() -> None:
    parse = ClamAVScanner._parse
    assert parse(b"stream: OK\0").status == "clean"
    infected = parse(b"stream: Win.Test.EICAR_HDB-1 FOUND\0")
    assert infected.status == "infected" and infected.signature == "Win.Test.EICAR_HDB-1"
    with pytest.raises(ProviderError):
        parse(b"INSTREAM size limit exceeded. ERROR\0")


def test_plat_f12_t19_requires_authentication() -> None:
    client = APIClient()
    assert client.post("/api/v1/files/presign", {}, format="json").status_code == 401
    assert client.get(f"/api/v1/files/{uuid4()}").status_code == 401
