"""Upload lifecycle: presign, complete (sniff + hash), scan, download and delete. Outside callers use `storage`."""

import os
import re
import unicodedata
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

import magic
import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.events import emit
from crowdraise.files import policy, s3
from crowdraise.files.models import Document
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

SNIFF_BYTES = 8192
RETRY_COUNTDOWNS = (60, 300, 900)
_OOXML_BY_EXTENSION = {".docx": policy.DOCX, ".xlsx": policy.XLSX, ".pptx": policy.PPTX}
_TEXT_BY_EXTENSION = {".md": policy.MARKDOWN, ".markdown": policy.MARKDOWN, ".csv": policy.CSV}

AccessRule = Callable[[User, Document], bool]
_access_rules: dict[str, list[AccessRule]] = {}


class ScanRetryScheduled(Exception):  # noqa: N818 - control flow for the Celery task, not an error
    """The scanner was unreachable; the task must ask Celery to retry after `countdown` seconds."""

    def __init__(self, countdown: int) -> None:
        super().__init__(countdown)
        self.countdown = countdown


def register_access_rule(kind: str, rule: AccessRule) -> None:
    """Let non-owners read documents of `kind`: `rule(user, document)` returns True to allow."""
    _access_rules.setdefault(kind, []).append(rule)


def clear_access_rules() -> None:
    _access_rules.clear()


def sanitize_filename(name: str) -> str:
    """Basename only, no control characters or quotes, at most 255 characters; `file` when nothing is left."""
    base = re.split(r"[\\/]", unicodedata.normalize("NFC", name))[-1]
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '"<>:|?*').strip(" .")
    if len(base) > 255:
        stem, ext = os.path.splitext(base)
        base = stem[: 255 - len(ext)] + ext
    return base or "file"


def _policy(kind: str) -> policy.KindPolicy:
    try:
        return policy.POLICIES[kind]
    except KeyError:
        raise DomainError("validation_error", "Unknown document kind.", 400, {"kind": kind}) from None


def _too_large(max_bytes: int) -> DomainError:
    return DomainError("file_too_large", "The file is too large.", 400, {"max_bytes": max_bytes})


def _type_not_allowed(allowed: tuple[str, ...]) -> DomainError:
    return DomainError("file_type_not_allowed", "This file type is not allowed.", 400, {"allowed": list(allowed)})


def _key(kind: str, owner_id: Any, document_id: Any) -> str:
    return f"documents/{kind}/{owner_id}/{document_id}"


def presign_upload(
    owner: User, kind: str, filename: str, size: int, mime: str
) -> tuple[Document, dict[str, Any], datetime]:
    pol = _policy(kind)
    if size > pol.max_bytes:
        raise _too_large(pol.max_bytes)
    if size < 1:
        raise DomainError("validation_error", "The file is empty.", 400, {"size": size})
    declared = mime.strip().lower()
    safe = sanitize_filename(filename)
    if declared not in pol.mimes:
        raise _type_not_allowed(pol.mimes)
    document_id = uuid.uuid4()
    document = Document.objects.create(
        id=document_id,
        owner=owner,
        kind=kind,
        filename=safe,
        s3_key=_key(kind, owner.pk, document_id),
        declared_mime=declared,
        size=size,
    )
    post = s3.presign_post(document.s3_key, declared, pol.max_bytes)
    return document, post, timezone.now() + s3.expiry_delta()


def get_for_user(document_id: Any, user: User) -> Document:
    """The document if `user` owns it or an access rule allows it; otherwise 404 `not_found` (no hint it exists)."""
    document = Document.objects.filter(pk=document_id, deleted_at__isnull=True).first()
    if document is None:
        raise DomainError("not_found", "Not found.", 404)
    if document.owner_id != user.pk and not any(rule(user, document) for rule in _access_rules.get(document.kind, [])):
        raise DomainError("not_found", "Not found.", 404)
    return document


def _sniff(head: bytes, filename: str, allowed: tuple[str, ...]) -> str:
    sniffed = magic.from_buffer(head, mime=True)
    ext = os.path.splitext(filename)[1].lower()
    if sniffed in ("application/zip", "application/octet-stream") and _OOXML_BY_EXTENSION.get(ext) in allowed:
        if head[:4] == b"PK\x03\x04":
            return _OOXML_BY_EXTENSION[ext]
    if sniffed == "text/plain" and _TEXT_BY_EXTENSION.get(ext) in allowed:
        return _TEXT_BY_EXTENSION[ext]
    return str(sniffed)


def _discard(document: Document) -> None:
    s3.delete(document.s3_key)
    document.delete()


def complete_upload(document_id: Any, user: User) -> Document:
    """Verify the uploaded object (size, real type), hash it and queue the scan. Idempotent."""
    document = Document.objects.filter(pk=document_id, owner=user, deleted_at__isnull=True).first()
    if document is None:
        raise DomainError("not_found", "Not found.", 404)
    if document.upload_status == Document.UploadStatus.UPLOADED:
        return document
    pol = _policy(document.kind)
    size = s3.head_size(document.s3_key)
    if size is None:
        raise DomainError("upload_not_found", "No uploaded file was found for this document.", 400)
    if size > pol.max_bytes or size < 1:
        _discard(document)
        raise _too_large(pol.max_bytes)
    sniffed = _sniff(s3.read_head(document.s3_key, SNIFF_BYTES), document.filename, pol.mimes)
    if sniffed not in pol.mimes:
        _discard(document)
        raise _type_not_allowed(pol.mimes)
    digest = s3.sha256_of(document.s3_key)
    with transaction.atomic():
        locked = Document.objects.select_for_update(no_key=True).get(pk=document.pk)
        if locked.upload_status == Document.UploadStatus.UPLOADED:
            return locked
        locked.mime = sniffed
        locked.size = size
        locked.sha256 = digest
        locked.upload_status = Document.UploadStatus.UPLOADED
        locked.scan_status = Document.ScanStatus.PENDING
        locked.save(update_fields=["mime", "size", "sha256", "upload_status", "scan_status", "updated_at"])
        _schedule_scan(locked.pk)
    return locked


def _schedule_scan(document_id: Any) -> None:
    from crowdraise.files.tasks import scan_document

    transaction.on_commit(lambda: scan_document.delay(str(document_id)))


def scan(document_id: str, *, retries_so_far: int) -> None:
    """Scan one document. Raises `ScanRetryScheduled` when the scanner is down and retries remain."""
    document = Document.objects.filter(pk=document_id, deleted_at__isnull=True).first()
    if document is None or document.upload_status != Document.UploadStatus.UPLOADED:
        return
    if document.scan_status != Document.ScanStatus.PENDING:
        return
    stream = s3.open_stream(document.s3_key)
    try:
        result = providers.get("malware_scan").scan(stream)
    except (ProviderError, ProviderUnavailable) as exc:
        if retries_so_far < len(RETRY_COUNTDOWNS):
            raise ScanRetryScheduled(RETRY_COUNTDOWNS[retries_so_far]) from exc
        _finish_scan(document, Document.ScanStatus.ERROR, "document.scan_failed", {})
        logger.error("files.scan_failed", document_id=str(document.pk))
        return
    finally:
        stream.close()
    if result.status == "infected":
        s3.delete(document.s3_key)
        _finish_scan(document, Document.ScanStatus.INFECTED, "document.infected", {"signature": result.signature})
        logger.warning("files.infected", document_id=str(document.pk), signature=result.signature)
    else:
        _finish_scan(document, Document.ScanStatus.CLEAN, "document.clean", {})


def _finish_scan(document: Document, status: str, event: str, extra: dict[str, Any]) -> None:
    with transaction.atomic():
        document.scan_status = status
        document.scanned_at = timezone.now()
        document.save(update_fields=["scan_status", "scanned_at", "updated_at"])
        emit(
            event,
            {"document_id": str(document.pk), "kind": document.kind, "owner_id": str(document.owner_id), **extra},
            dedupe_key=f"{event}:{document.pk}",
        )


def _not_ready(document: Document) -> DomainError:
    return DomainError("file_not_ready", "The file is not ready yet.", 409, {"scan_status": document.scan_status})


def presign_download(document: Document, user: User) -> tuple[str, datetime]:
    document = get_for_user(document.pk, user)
    if document.upload_status != Document.UploadStatus.UPLOADED or document.scan_status != Document.ScanStatus.CLEAN:
        raise _not_ready(document)
    return s3.presign_get(document.s3_key, document.filename), timezone.now() + s3.expiry_delta()


def require_clean(document_id: Any, user: User) -> Document:
    """The document if `user` may read it and it is clean; 409 `file_not_ready` or 404 otherwise."""
    document = get_for_user(document_id, user)
    if document.scan_status != Document.ScanStatus.CLEAN:
        raise _not_ready(document)
    return document


def read_bytes(document: Document) -> bytes:
    if document.scan_status != Document.ScanStatus.CLEAN or document.deleted_at is not None:
        raise _not_ready(document)
    return b"".join(s3.iter_chunks(document.s3_key))


def put_bytes(owner: User, kind: str, filename: str, data: bytes, mime: str) -> Document:
    """Store server-generated content with the same checks as an upload (size, real type, hash, scan)."""
    pol = _policy(kind)
    if len(data) > pol.max_bytes:
        raise _too_large(pol.max_bytes)
    safe = sanitize_filename(filename)
    sniffed = _sniff(data[:SNIFF_BYTES], safe, pol.mimes)
    if sniffed not in pol.mimes:
        raise _type_not_allowed(pol.mimes)
    import hashlib

    document_id = uuid.uuid4()
    key = _key(kind, owner.pk, document_id)
    s3.put(key, data, sniffed)
    with transaction.atomic():
        document = Document.objects.create(
            id=document_id,
            owner=owner,
            kind=kind,
            filename=safe,
            s3_key=key,
            declared_mime=mime.strip().lower(),
            mime=sniffed,
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            upload_status=Document.UploadStatus.UPLOADED,
        )
        _schedule_scan(document.pk)
    return document


def delete(document: Document) -> None:
    """Remove the object and mark the row deleted (the row stays for audit)."""
    s3.delete(document.s3_key)
    document.deleted_at = timezone.now()
    document.save(update_fields=["deleted_at", "updated_at"])
