"""The global knowledge base (MENT-F01): text extraction, adding, removing, indexing and seeding documents.

ADVS owns chunking, embedding and Chroma; this module only decides what a knowledge document is.
"""

import hashlib
import io
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog
import yaml
from django.conf import settings
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.advisory import rag
from crowdraise.advisory.models import IndexRecord
from crowdraise.audit import services as audit
from crowdraise.audit.pii import assert_no_pii
from crowdraise.files import policy, storage
from crowdraise.files.models import Document
from crowdraise.mentor.models import KnowledgeDoc
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

SOURCE_TYPE = "kb_doc"
KIND = "kb_source"
VERSION = 1
MIN_TEXT = 200
MIN_SEED_BODY = 1500
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_BLANK_LINES = re.compile(r"\n{3,}")
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
Status = KnowledgeDoc.Status
Failure = KnowledgeDoc.FailureCode


class ExtractionError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# --- Text ----------------------------------------------------------------------------------------------------------


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ExtractionError(Failure.EXTRACTION_FAILED)
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    except ExtractionError:
        raise
    except Exception as exc:  # pypdf raises many types for a damaged file
        raise ExtractionError(Failure.EXTRACTION_FAILED) from exc


def _docx_text(data: bytes) -> str:
    from docx import Document as DocxDocument

    try:
        document = DocxDocument(io.BytesIO(data))
        parts = [paragraph.text for paragraph in document.paragraphs]
        parts += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        return "\n".join(parts)
    except Exception as exc:  # python-docx raises many types for a damaged file
        raise ExtractionError(Failure.EXTRACTION_FAILED) from exc


def _plain_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError(Failure.EXTRACTION_FAILED) from exc


_EXTRACTORS: dict[str, Callable[[bytes], str]] = {
    policy.PDF: _pdf_text,
    policy.DOCX: _docx_text,
    policy.MARKDOWN: _plain_text,
    policy.PLAIN: _plain_text,
}


def normalize_text(text: str) -> str:
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    return _BLANK_LINES.sub("\n\n", text).strip()


def _checked(text: str) -> str:
    text = normalize_text(text)
    if len(text) < MIN_TEXT:
        raise ExtractionError(Failure.EMPTY_TEXT)
    if len(text) > settings.KB_MAX_TEXT_CHARS:
        raise ExtractionError(Failure.TEXT_TOO_LARGE)
    return text


def extract_text(row: KnowledgeDoc) -> str:
    """The normalised text of an uploaded document, or of a seed's file. Raises `ExtractionError(code)`."""
    if row.document is None:
        path = Path(settings.KB_SEED_DIR) / (row.seed_key or "")
        if not row.seed_key or not path.is_file():
            raise ExtractionError(Failure.EXTRACTION_FAILED)
        try:
            return _checked(_parse_seed(path).body)
        except ValueError as exc:
            raise ExtractionError(Failure.EXTRACTION_FAILED) from exc
    extractor = _EXTRACTORS.get(row.document.mime)
    if extractor is None:
        raise ExtractionError(Failure.EXTRACTION_FAILED)
    return _checked(extractor(storage.read_bytes(row.document)))


def index_sources() -> Iterator[dict[str, Any]]:
    """`rag.index_source` arguments of every indexed document, for `reindex_rag --kb`."""
    rows = KnowledgeDoc.objects.filter(deleted_at__isnull=True, status=Status.INDEXED).select_related("document")
    for row in rows:
        try:
            yield _source(row, extract_text(row))
        except (ExtractionError, DomainError):
            logger.warning("kb.reindex_skipped", kb_document_id=str(row.pk))


def _source(row: KnowledgeDoc, text: str) -> dict[str, Any]:
    return {
        "startup": None,
        "source_type": SOURCE_TYPE,
        "source_id": str(row.pk),
        "version": VERSION,
        "title": row.title,
        "text": text,
    }


# --- Admin operations ----------------------------------------------------------------------------------------------


def _field_error(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _check_reason(reason: str) -> None:
    try:
        assert_no_pii(reason)  # it goes to the audit log, which refuses personal data
    except ValueError:
        raise _field_error("reason", "Don't include email addresses.") from None


def list_documents(status: str | None, topic: str | None) -> QuerySet[KnowledgeDoc]:
    rows = KnowledgeDoc.objects.filter(deleted_at__isnull=True).select_related("created_by")
    if status:
        if status not in Status.values:
            raise _field_error("status", f"Must be one of: {', '.join(Status.values)}.")
        rows = rows.filter(status=status)
    if topic:
        if topic not in KnowledgeDoc.Topic.values:
            raise _field_error("topic", f"Must be one of: {', '.join(KnowledgeDoc.Topic.values)}.")
        rows = rows.filter(topic=topic)
    return rows


def add_document(admin: User, *, document_id: Any, title: str, source: str, topic: str, reason: str) -> KnowledgeDoc:
    from crowdraise.mentor.tasks import index_kb_document

    _check_reason(reason)
    document = Document.objects.filter(pk=document_id, owner=admin, deleted_at__isnull=True).first()
    if document is None:
        raise DomainError("not_found", "Not found.", 404)
    if document.kind != KIND:
        raise _field_error("document_id", "Document must be uploaded as a knowledge-base source.")
    document = storage.require_clean(document.pk, admin)
    exists = DomainError("kb_document_exists", "This document is already in the knowledge base.", 409)
    live = KnowledgeDoc.objects.filter(deleted_at__isnull=True)
    if live.filter(document=document).exists():
        raise exists
    twin = live.filter(document__sha256=document.sha256).values_list("pk", flat=True).first()
    if twin is not None:
        raise DomainError(
            "kb_duplicate_content",
            "A document with the same content is already in the knowledge base.",
            409,
            {"existing_id": str(twin)},
        )
    try:
        with transaction.atomic():
            row = KnowledgeDoc.objects.create(
                title=title, source=source, topic=topic, document=document, created_by=admin
            )
            audit.record(
                actor=admin,
                action="kb.document_added",
                target_type="knowledge_doc",
                target_id=row.pk,
                after={"topic": row.topic, "status": row.status},
                reason=reason,
            )
            row_id = str(row.pk)
            transaction.on_commit(lambda: index_kb_document.delay(row_id))
    except IntegrityError:  # the same document was added at the same moment
        raise exists from None
    return row


def _delete_chunks(row: KnowledgeDoc) -> None:
    rag.delete_source(SOURCE_TYPE, str(row.pk))


def remove_document(admin: User, kb_document_id: Any, reason: str) -> None:
    """Chunks go first: when the vector store is down nothing changes, so no "removed" document feeds answers."""
    _check_reason(reason)
    with transaction.atomic():
        row = KnowledgeDoc.objects.select_for_update().filter(pk=kb_document_id, deleted_at__isnull=True).first()
        if row is None:
            raise DomainError("not_found", "Not found.", 404)
        try:
            _delete_chunks(row)
        except (ProviderError, ProviderUnavailable):
            raise DomainError(
                "provider_unavailable", "The knowledge store is temporarily unavailable. Try again shortly.", 503
            ) from None
        before = {"topic": row.topic, "status": row.status}
        row.deleted_at = timezone.now()
        row.deleted_by = admin
        row.save(update_fields=["deleted_at", "deleted_by", "updated_at"])
        audit.record(
            actor=admin,
            action="kb.document_removed",
            target_type="knowledge_doc",
            target_id=row.pk,
            before=before,
            after={"removed": True},
            reason=reason,
        )
        if row.document is not None:
            storage.delete(row.document)


# --- Indexing ------------------------------------------------------------------------------------------------------


def _fail(row: KnowledgeDoc, code: str) -> None:
    KnowledgeDoc.objects.filter(pk=row.pk, status=Status.PENDING).update(
        status=Status.FAILED, failure_code=code, updated_at=timezone.now()
    )


def start_indexing(row: KnowledgeDoc, text: str | None = None) -> bool:
    """Extract the text and hand it to ADVS. False when extraction failed (the row then says why)."""
    try:
        text = extract_text(row) if text is None else _checked(text)
    except ExtractionError as error:
        _fail(row, error.code)
        logger.warning("kb.extraction_failed", kb_document_id=str(row.pk), code=error.code)
        return False
    KnowledgeDoc.objects.filter(pk=row.pk).update(
        content_sha256=_digest(text), text_chars=len(text), updated_at=timezone.now()
    )
    rag.index_source(**_source(row, text))
    return True


def settle(row: KnowledgeDoc, *, give_up: bool = False) -> bool:
    """Copy ADVS's result onto the row. False while it is still pending (unless `give_up`)."""
    if KnowledgeDoc.objects.filter(pk=row.pk, deleted_at__isnull=False).exists():
        _delete_chunks(row)  # removed while it was being indexed
        return True
    record = IndexRecord.objects.filter(collection=rag.KB_GLOBAL, source_type=SOURCE_TYPE, source_id=row.pk).first()
    if record is not None and record.status == IndexRecord.Status.INDEXED:
        KnowledgeDoc.objects.filter(pk=row.pk).update(
            status=Status.INDEXED,
            failure_code="",
            chunk_count=record.chunk_count,
            indexed_at=timezone.now(),
            updated_at=timezone.now(),
        )
        return True
    if give_up or (record is not None and record.status == IndexRecord.Status.FAILED):
        _fail(row, Failure.INDEX_FAILED)
        logger.warning("kb.index_failed", kb_document_id=str(row.pk))
        return True
    return False


def mark_index_failed(row: KnowledgeDoc) -> None:
    _fail(row, Failure.INDEX_FAILED)


# --- Seeding -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SeedFile:
    key: str
    title: str
    topic: str
    source: str
    body: str


@dataclass(frozen=True)
class SeedResult:
    key: str
    outcome: str  # created, updated, unchanged, queued, skipped (removed), failed: <code>

    @property
    def failed(self) -> bool:
        return self.outcome.startswith("failed")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _parse_seed(path: Path) -> SeedFile:
    match = _FRONT_MATTER.match(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
    if match is None:
        raise ValueError("front matter is missing")
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        raise ValueError("front matter is not valid YAML") from None
    if not isinstance(meta, dict):
        raise ValueError("front matter is missing")
    for name, limit in (("title", 200), ("topic", 24), ("source", 500)):
        value = meta.get(name)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise ValueError(f"{name} is missing or invalid")
    if meta["topic"] not in KnowledgeDoc.Topic.values:
        raise ValueError(f"topic must be one of {', '.join(KnowledgeDoc.Topic.values)}")
    body = normalize_text(match.group(2))
    if len(body) < MIN_SEED_BODY:
        raise ValueError(f"the body has {len(body)} characters, at least {MIN_SEED_BODY} are needed")
    return SeedFile(path.name, meta["title"].strip(), meta["topic"], meta["source"].strip(), body)


def read_seeds(directory: Path) -> list[SeedFile]:
    """Every seed file, in name order; one `CommandError` names all the bad ones."""
    seeds: list[SeedFile] = []
    problems: list[str] = []
    paths = sorted(directory.glob("*.md"))
    if not paths:
        raise CommandError(f"No seed documents found in {directory}.")
    for path in paths:
        try:
            seeds.append(_parse_seed(path))
        except ValueError as exc:
            problems.append(f"{path.name}: {exc}")
    if problems:
        raise CommandError("; ".join(problems))
    return seeds


def seed_directory(
    directory: Path, *, force: bool = False, restore: bool = False, wait: bool = True
) -> Iterator[SeedResult]:
    """Create or refresh the curated documents. `wait=False` queues indexing and returns without its result, which is
    what a caller inside a transaction needs (nothing is indexed before it commits)."""
    for seed in read_seeds(directory):
        yield SeedResult(seed.key, _seed_one(seed, force=force, restore=restore, wait=wait))


def _seed_one(seed: SeedFile, *, force: bool, restore: bool, wait: bool) -> str:
    row = KnowledgeDoc.objects.filter(seed_key=seed.key).first()
    facts = {"title": seed.title, "topic": seed.topic, "source": seed.source, "content_sha256": _digest(seed.body)}
    outcome = "created" if row is None else "updated"
    if row is not None:
        if row.deleted_at is not None and not restore:
            return "skipped (removed)"
        same = all(getattr(row, name) == value for name, value in facts.items())
        settled = row.status == Status.INDEXED or (not wait and row.status == Status.PENDING)
        if same and settled and row.deleted_at is None and not force:
            return "unchanged"
        try:
            _delete_chunks(row)
        except (ProviderError, ProviderUnavailable):
            return f"failed: {Failure.INDEX_FAILED.value}"
    row, _ = KnowledgeDoc.objects.update_or_create(
        seed_key=seed.key,
        defaults={
            **facts,
            "curated": True,
            "status": Status.PENDING,
            "failure_code": "",
            "chunk_count": 0,
            "indexed_at": None,
            "deleted_at": None,
            "deleted_by": None,
        },
    )
    if not wait:
        from crowdraise.mentor.tasks import index_kb_document

        row_id = str(row.pk)
        transaction.on_commit(lambda: index_kb_document.delay(row_id))
        return outcome
    if start_indexing(row, seed.body):
        deadline = time.monotonic() + settings.KB_SEED_WAIT_SECONDS
        while not settle(row, give_up=time.monotonic() >= deadline):
            time.sleep(1)
    row.refresh_from_db()
    return outcome if row.status == Status.INDEXED else f"failed: {row.failure_code}"
