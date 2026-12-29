# mypy: ignore-errors
# ruff: noqa: S101
"""Knowledge-base ingestion (MENT-T01..T22, T28)."""

import json
import uuid

import pytest
from botocore.exceptions import ClientError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from crowdraise.advisory import rag
from crowdraise.advisory.models import IndexRecord
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.files import s3
from crowdraise.files.models import Document
from crowdraise.mentor import kb
from crowdraise.mentor.models import KnowledgeDoc
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

from .helpers import (
    KB,
    api,
    assert_no_text_leak,
    code,
    fields,
    kb_body,
    kb_file,
    make_docx,
    make_pdf,
    monitoring_admin,
    text,
)

pytestmark = pytest.mark.django_db


def add(client, document, **over):
    return client.post(KB, kb_body(document, **over), format="json")


def remove(client, row_id, reason="Out of date now"):
    return client.delete(f"{KB}/{row_id}", {"reason": reason} if reason is not None else None, format="json")


def added(client, admin, content=None, **file):
    document = kb_file(admin, content if content is not None else text(uuid.uuid4().hex), **file)
    response = add(client, document)
    assert response.status_code == 201, response.content
    return KnowledgeDoc.objects.get(pk=response.json()["id"])


def outcome(worker, client, admin, content, **file):
    row = added(client, admin, content, **file)
    worker.run()
    row.refresh_from_db()
    return row.status, row.failure_code


def stored(ai):
    return [key for key in ai.chunks if key[0] == "kb_global"]


def test_ment_t01_add_document(admin, admin_client):
    response = add(admin_client, kb_file(admin, text()))
    body = response.json()
    assert response.status_code == 201
    assert (body["status"], body["chunk_count"], body["curated"]) == ("pending", 0, False)
    assert body["created_by"] == {"id": str(admin.pk), "full_name": admin.full_name}
    assert body["failure_code"] is None and body["indexed_at"] is None
    entry = AuditLog.objects.get(action="kb.document_added")
    assert entry.target_id == body["id"] and entry.data["reason"] == "Zebra reason"
    assert "Zebra title" not in json.dumps(entry.data)


def test_ment_t02_worker_indexes_the_document(worker, ai, admin, admin_client):
    row = added(admin_client, admin)
    worker.run()
    row.refresh_from_db()
    assert row.status == "indexed" and row.chunk_count > 0 and row.indexed_at is not None
    record = IndexRecord.objects.get(source_type="kb_doc", source_id=row.pk)
    assert record.status == "indexed" and record.collection == "kb_global" and record.startup_id is None
    assert stored(ai) == [("kb_global", f"kb_doc:{row.pk}")]
    assert (row.text_chars, len(row.content_sha256)) == (400, 64)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("title", "x"),
        ("title", "x" * 201),
        ("source", ""),
        ("source", "x" * 501),
        ("topic", "nope"),
        ("document_id", "not-a-uuid"),
        ("reason", "abcd"),
        ("reason", "x" * 501),
        ("reason", "asked by someone@example.com"),
    ],
)
def test_ment_t03_validation(admin, admin_client, field, bad):
    assert list(fields(add(admin_client, kb_file(admin, text()), **{field: bad}))) == [field]
    assert not KnowledgeDoc.objects.exists()


def test_ment_t03_missing_fields_and_boundaries(admin, admin_client):
    missing = fields(admin_client.post(KB, {}, format="json"))
    assert set(missing) == {"document_id", "title", "source", "topic", "reason"}
    low = {"title": "ab", "source": "x", "reason": "abcde"}
    high = {"title": "x" * 200, "source": "x" * 500, "reason": "x" * 500}
    for number, edge in enumerate((low, high)):
        assert add(admin_client, kb_file(admin, text(f"edge {number}")), **edge).status_code == 201


def test_ment_t04_document_of_another_admin_or_unknown(admin_client):
    for document in (kb_file(monitoring_admin(), text()), uuid.uuid4()):
        response = add(admin_client, document)
        assert response.status_code == 404 and code(response) == "not_found"


def test_ment_t05_wrong_kind(admin, admin_client):
    document = kb_file(admin, make_pdf("a cv"), "cv.pdf", kind="cv", mime="application/pdf")
    assert list(fields(add(admin_client, document))) == ["document_id"]


@pytest.mark.parametrize("scan", ["pending", "infected"])
def test_ment_t06_file_not_ready(admin, admin_client, scan):
    document = kb_file(admin, text())
    Document.objects.filter(pk=document.pk).update(scan_status=scan)
    response = add(admin_client, document)
    assert response.status_code == 409 and code(response) == "file_not_ready"
    assert response.json()["error"]["details"]["scan_status"] == scan


def test_ment_t07_same_document_twice(admin, admin_client, monkeypatch):
    document = kb_file(admin, text())
    first = add(admin_client, document)
    second = add(admin_client, document)
    assert second.status_code == 409 and code(second) == "kb_document_exists"
    # Removing the entry also deletes the file, so the same document can only come back if its file still exists.
    monkeypatch.setattr("crowdraise.files.storage.delete", lambda document: None)
    assert remove(admin_client, first.json()["id"]).status_code == 204
    assert add(admin_client, document).status_code == 201


def test_ment_t07_simultaneous_add_is_a_conflict(admin, admin_client, monkeypatch):
    document = kb_file(admin, text())
    original = KnowledgeDoc.objects.create

    def create(**kwargs):
        original(**kwargs)  # another request won the race after our check
        return original(**kwargs)

    monkeypatch.setattr(KnowledgeDoc.objects, "create", create)
    response = add(admin_client, document)
    assert response.status_code == 409 and code(response) == "kb_document_exists"


def test_ment_t08_duplicate_content(admin, admin_client):
    first = add(admin_client, kb_file(admin, text())).json()
    second = add(admin_client, kb_file(admin, text(), "copy.md"))
    assert second.status_code == 409 and code(second) == "kb_duplicate_content"
    assert second.json()["error"]["details"] == {"existing_id": first["id"]}


@pytest.mark.parametrize(
    ("name", "mime", "make"),
    [
        ("a.md", "text/markdown", str.encode),
        ("a.txt", "text/plain", str.encode),
        ("a.pdf", "application/pdf", make_pdf),
        ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", make_docx),
    ],
)
def test_ment_t09_extraction(admin, admin_client, name, mime, make):
    row = added(admin_client, admin, make(text("Extractable")), name=name, mime=mime)
    found = kb.extract_text(row)
    assert found.count("Extractable") >= 7 and "\r" not in found and found == found.strip()
    assert name != "a.docx" or "Table cell text" in found


def test_ment_t10_corrupt_and_protected_pdf(worker, admin, admin_client):
    broken = b"%PDF-1.4\n" + b"garbage " * 100
    for number, data in enumerate((broken, make_pdf(text(), password="secret"))):  # noqa: S106
        result = outcome(worker, admin_client, admin, data, name=f"{number}.pdf", mime="application/pdf")
        assert result == ("failed", "extraction_failed")


def test_ment_t11_no_text(worker, admin, admin_client):
    scan = outcome(worker, admin_client, admin, make_pdf(""), name="scan.pdf", mime="application/pdf")
    short = outcome(worker, admin_client, admin, "x" * 100, name="short.txt", mime="text/plain")
    assert scan == short == ("failed", "empty_text")


def test_ment_t12_text_too_large(worker, admin, admin_client, settings):
    settings.KB_MAX_TEXT_CHARS = 1000
    assert outcome(worker, admin_client, admin, text("fits", 900)) == ("indexed", "")
    assert outcome(worker, admin_client, admin, text("large", 1200)) == ("failed", "text_too_large")


def test_ment_t13_encodings(admin, admin_client, worker):
    good = "\ufeff" + text("With a mark")
    row = added(admin_client, admin, good.encode(), name="bom.txt", mime="text/plain")
    assert kb.extract_text(row).startswith("With a mark")
    with pytest.raises(kb.ExtractionError) as error:
        kb._plain_text(text().encode() + b"\xff\xfe\xfa")
    assert error.value.code == "extraction_failed"


def test_ment_t14_normalisation():
    assert kb.normalize_text(" a\x00b\x07\tc\r\nd\n\n\n\n\n\ne\x9f ") == "ab\tc\nd\n\ne"


def test_ment_t15_provider_down(worker, admin, admin_client, monkeypatch):
    def down(**kwargs):
        raise ProviderUnavailable("llm")

    monkeypatch.setattr(rag, "index_source", down)
    assert outcome(worker, admin_client, admin, text()) == ("failed", "index_failed")
    assert worker.countdowns == [60, 300]


def test_ment_t15_storage_down_is_retried(worker, admin, admin_client, monkeypatch):
    def down(row):
        raise ClientError({"Error": {"Code": "503"}}, "GetObject")

    monkeypatch.setattr(kb, "extract_text", down)
    assert outcome(worker, admin_client, admin, text()) == ("failed", "index_failed")
    assert worker.countdowns == [60, 300]


@pytest.mark.parametrize(
    ("final", "after", "expected", "polls"),
    [
        ("indexed", 3, ("indexed", ""), 3),
        ("pending", None, ("failed", "index_failed"), 36),
        ("failed", 0, ("failed", "index_failed"), 0),
    ],
)
def test_ment_t16_waiting_for_the_index(worker, admin, admin_client, monkeypatch, final, after, expected, polls):
    row = added(admin_client, admin)
    looks = []
    original = kb.settle

    def index_source(**kwargs):
        IndexRecord.objects.create(
            collection="kb_global",
            source_type="kb_doc",
            source_key=f"kb_doc:{row.pk}",
            source_id=row.pk,
            source_version=1,
            content_hash="x",
        )

    def settle(doc, **kwargs):
        if len(looks) == after:
            IndexRecord.objects.filter(source_id=row.pk).update(status=final, chunk_count=2)
        looks.append(1)
        return original(doc, **kwargs)

    monkeypatch.setattr(rag, "index_source", index_source)
    monkeypatch.setattr(kb, "settle", settle)
    worker.run()
    row.refresh_from_db()
    assert (row.status, row.failure_code) == expected
    assert worker.countdowns == [5] * polls


def test_ment_t17_list(admin, admin_client):
    rows = [
        KnowledgeDoc.objects.create(title=f"Doc {n}", source="s", topic="gtm" if n < 5 else "pmf", created_by=admin)
        for n in range(23)
    ]
    for n in range(2):
        KnowledgeDoc.objects.create(title=f"Seed {n}", source="s", topic="pmf", seed_key=f"{n}.md", status="indexed")
    KnowledgeDoc.objects.filter(pk__in=[row.pk for row in rows[:3]]).update(deleted_at=rows[0].created_at)
    with CaptureQueriesContext(
        connection,
    ) as queries:
        first = admin_client.get(KB).json()
    own = [q for q in queries.captured_queries if "mentor_knowledgedoc" in q["sql"]]
    assert len(own) == 1
    second = admin_client.get(KB, {"cursor": first["next_cursor"]}).json()
    titles = [row["title"] for row in first["results"] + second["results"]]
    assert len(titles) == 22 and second["next_cursor"] is None
    assert titles[:3] == ["Seed 1", "Seed 0", "Doc 22"] and titles[-1] == "Doc 3"
    assert first["results"][0]["created_by"] is None
    assert len(admin_client.get(KB, {"status": "indexed"}).json()["results"]) == 2
    assert len(admin_client.get(KB, {"topic": "gtm"}).json()["results"]) == 2
    for name in ("status", "topic"):
        assert list(fields(admin_client.get(KB, {name: "nope"}))) == [name]


def test_ment_t18_delete_removes_chunks(worker, ai, admin, admin_client):
    row = added(admin_client, admin)
    worker.run()
    key = row.document.s3_key
    assert stored(ai) and s3.head_size(key) is not None
    assert remove(admin_client, row.pk, "Zebra goodbye").status_code == 204
    assert not stored(ai) and s3.head_size(key) is None
    assert admin_client.get(KB).json()["results"] == []
    row.refresh_from_db()
    assert row.deleted_at is not None and row.deleted_by == admin and row.document.deleted_at is not None
    entry = AuditLog.objects.get(action="kb.document_removed")
    assert entry.data["reason"] == "Zebra goodbye" and "Zebra title" not in json.dumps(entry.data)
    again = remove(admin_client, row.pk)
    assert again.status_code == 404 and code(again) == "not_found"


@pytest.mark.parametrize("reason", [None, "abcd"])
def test_ment_t19_delete_needs_a_reason(admin, admin_client, reason):
    row = added(admin_client, admin)
    assert list(fields(remove(admin_client, row.pk, reason))) == ["reason"]
    row.refresh_from_db()
    assert row.deleted_at is None


@pytest.mark.parametrize("error", [ProviderError("down"), ProviderUnavailable("llm")])
def test_ment_t20_delete_while_the_store_is_down(worker, ai, admin, admin_client, error):
    row = added(admin_client, admin)
    worker.run()
    ai.client.script("/v1/rag/delete", error)
    response = remove(admin_client, row.pk)
    assert response.status_code == 503 and code(response) == "provider_unavailable"
    assert [r["status"] for r in admin_client.get(KB).json()["results"]] == ["indexed"]
    assert stored(ai) and not AuditLog.objects.filter(action="kb.document_removed").exists()


def test_ment_t21_delete_before_and_during_indexing(worker, ai, admin, admin_client, monkeypatch):
    before = added(admin_client, admin)
    remove(admin_client, before.pk)
    worker.run()
    assert not stored(ai) and not IndexRecord.objects.filter(source_id=before.pk).exists()

    during = added(admin_client, admin)
    worker.step()  # text handed to ADVS; its task and our poll are queued
    KnowledgeDoc.objects.filter(pk=during.pk).update(deleted_at=during.created_at)
    worker.run()
    assert not stored(ai) and not IndexRecord.objects.filter(source_id=during.pk).exists()


def test_ment_t22_permissions(owner, investor, engineer, admin_other, admin, admin_client):
    row = added(admin_client, admin)
    body = kb_body(kb_file(admin, text("other")))
    calls = [
        lambda c: c.get(KB),
        lambda c: c.post(KB, body, format="json"),
        lambda c: c.delete(f"{KB}/{row.pk}", {"reason": "because"}, format="json"),
    ]
    for call in calls:
        for user in (owner, investor, engineer, admin_other):
            response = call(api(user))
            assert response.status_code == 403 and code(response) == "forbidden_role"
        assert call(api()).status_code == 401
        no_mfa = api()
        no_mfa.force_authenticate(admin)
        assert call(no_mfa).status_code == 403
        assert call(api(AdminFactory(super=True))).status_code in (200, 201, 204, 404)


def test_ment_t28_logs(worker, admin, admin_client, json_logs):
    row = added(admin_client, admin, text("Quokka paragraph"))
    worker.run()
    remove(admin_client, row.pk, "Quokka reason")
    broken = added(admin_client, admin, b"%PDF-1.4 Quokka broken " * 20, name="b.pdf", mime="application/pdf")
    worker.run()
    broken.refresh_from_db()
    assert broken.status == "failed"
    assert any(line["event"] == "kb.extraction_failed" for line in json_logs)
    logs = json.dumps(json_logs)
    assert "Quokka" not in logs and "Zebra" not in logs
    assert_no_text_leak(json_logs, "Zebra title", "Zebra source")
