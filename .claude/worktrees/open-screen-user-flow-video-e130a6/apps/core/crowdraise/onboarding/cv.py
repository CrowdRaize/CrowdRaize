"""CV import (ONBD-F04): read a clean CV, ask the AI to map it to profile fields, let the user apply what they accept.

The CV text is the person's own content: it goes to the AI only inside a data block, is encrypted at rest and never
logged or returned by the API."""

import io
import re
from typing import Any
from urllib.parse import urlparse

import structlog
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from crowdraise import jobs
from crowdraise.accounts.models import Role, User
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.jobs.models import Job
from crowdraise.onboarding import profiles, suggestions
from crowdraise.onboarding.models import CVExtraction
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

TEXT_LIMIT = 40_000
MIN_TEXT = 50
JOB_KIND = "onboarding.cv_extract"
MAX_ATTEMPTS = 3  # the job runner tries a retryable failure twice more (jobs.tasks.MAX_RETRIES)
MAP = ("onboarding_cv_map", "onboarding_cv_map", "v1")
AI_FAILURES = ("ai_invalid_output", "ai_paused", "ai_quota_exceeded")


class Unreadable(Exception):  # noqa: N818 - internal signal
    pass


_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>()\"'\\,;]+|(?:linkedin\.com/in/[^\s<>()\"'\\,;]+|github\.com/[^\s<>()\"'\\,;]+)",
    re.IGNORECASE,
)
_IGNORED_HOSTS = frozenset(
    {
        "schemas.openxmlformats.org",
        "schemas.microsoft.com",
        "www.w3.org",
        "w3.org",
        "purl.org",
        "ns.adobe.com",
        "linkedin.com",
        "www.linkedin.com",
        "github.com",
        "www.github.com",
    }
)


def _normalize_url(raw: str) -> str | None:
    text = raw.strip().rstrip(".,;:)>]\"'")
    if not text or text.lower().startswith(("mailto:", "tel:", "javascript:")):
        return None
    if text.lower().startswith("http://"):
        text = "https://" + text[7:]
    elif "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or "." not in host:
        return None
    return text[:300]


def extract_links(text: str) -> dict[str, str]:
    """Deterministically extract LinkedIn, GitHub, and portfolio website URLs from CV text and annotations."""
    found: dict[str, str] = {}
    for match in _URL_RE.findall(text):
        url = _normalize_url(match)
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").strip("/")
        if host == "linkedin.com" or host.endswith(".linkedin.com"):
            if "linkedin" not in found and path:
                found["linkedin"] = url
        elif host == "github.com" or host.endswith(".github.com"):
            if "github" not in found and path:
                found["github"] = url
        elif "website" not in found and host not in _IGNORED_HOSTS:
            found["website"] = url
    return found


def _pdf_page_uris(page: Any) -> list[str]:
    uris: list[str] = []
    annots = page.get("/Annots") or []
    try:
        annot_list = annots.get_object() if hasattr(annots, "get_object") else annots
    except Exception:  # noqa: BLE001
        return uris
    for ref in annot_list or []:
        try:
            obj = ref.get_object() if hasattr(ref, "get_object") else ref
            action = obj.get("/A")
            if hasattr(action, "get_object"):
                action = action.get_object()
            uri = action.get("/URI") if isinstance(action, dict) else None
            if isinstance(uri, str) and uri.strip():
                uris.append(uri.strip())
        except Exception:  # noqa: BLE001
            logger.debug("cv.invalid_pdf_annotation")
    return uris


def _pdf_text(data: bytes) -> tuple[str, bool]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Unreadable("encrypted")
        parts: list[str] = []
        uris: list[str] = []
        size = 0
        for number, page in enumerate(reader.pages, start=1):  # stop early: a long CV never costs more than the limit
            text = page.extract_text() or ""
            parts.append(text)
            uris.extend(_pdf_page_uris(page))
            size += len(text)
            if size > TEXT_LIMIT:
                if uris:
                    parts.append("Links: " + " ".join(dict.fromkeys(uris)))
                return "\n".join(parts), number < len(reader.pages) or size > TEXT_LIMIT
        if uris:
            parts.append("Links: " + " ".join(dict.fromkeys(uris)))
        return "\n".join(parts), False
    except (PyPdfError, ValueError, KeyError, OSError, TypeError) as exc:
        raise Unreadable(type(exc).__name__) from exc


def _docx_text(data: bytes) -> str:
    from docx import Document as DocxDocument

    try:
        document = DocxDocument(io.BytesIO(data))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.extend(cell.text for cell in row.cells)
        uris = [
            rel._target
            for rel in document.part.rels.values()
            if getattr(rel, "reltype", "").endswith("/hyperlink") and isinstance(getattr(rel, "_target", None), str)
        ]
        if uris:
            parts.append("Links: " + " ".join(dict.fromkeys(uris)))
        return "\n".join(parts)
    except Exception as exc:  # noqa: BLE001 - python-docx raises many types for a damaged file
        raise Unreadable(type(exc).__name__) from exc


def read_text(document: Document, data: bytes) -> tuple[str, bool]:
    """`(normalised text, truncated)`; raises `Unreadable` for scans, encrypted files and near-empty text."""
    raw, cut = _pdf_text(data) if document.mime == "application/pdf" else (_docx_text(data), False)
    text = " ".join(raw.split())
    if len(text) < MIN_TEXT:
        raise Unreadable("too_short")
    return (text[:TEXT_LIMIT], True) if cut or len(text) > TEXT_LIMIT else (text, False)


def _document_for(user: User, document_id: Any) -> Document:
    try:
        document = Document.objects.filter(pk=document_id, owner=user, deleted_at__isnull=True).first()
    except (ValueError, TypeError, ValidationError):  # a malformed id is a 404, never a 500
        document = None
    if document is None:
        raise DomainError("not_found", "Not found.", 404)
    return document


def start(user: User, document_id: Any) -> tuple[CVExtraction, Job]:
    document = _document_for(user, document_id)
    if document.kind != Document.Kind.CV:
        raise DomainError("wrong_document_kind", "This file is not a CV.", 400)
    if document.scan_status != Document.ScanStatus.CLEAN:
        raise DomainError(
            "document_not_ready", "The file is not ready yet.", 400, {"scan_status": document.scan_status}
        )
    with transaction.atomic():
        pending = (
            CVExtraction.objects.select_for_update()
            .filter(user=user, document=document, status=CVExtraction.Status.PENDING)
            .first()
        )
        if pending is not None and pending.job is not None:
            return pending, pending.job
        extraction = CVExtraction.objects.create(user=user, document=document, role=profiles.role_of(user))
        job = jobs.start(
            JOB_KIND, owner=user, target=("cv_extraction", extraction.pk), params={"extraction_id": str(extraction.pk)}
        )
        extraction.job = job
        extraction.save(update_fields=["job", "updated_at"])
    return extraction, job


def _fail(extraction: CVExtraction, code: str) -> dict[str, Any]:
    extraction.status = CVExtraction.Status.FAILED
    extraction.error_code = code
    extraction.save(update_fields=["status", "error_code", "updated_at"])
    return {"status": "failed", "error_code": code}


def run_extraction(job: Job, *, extraction_id: str) -> dict[str, Any]:
    extraction = CVExtraction.objects.select_related("document", "user").get(pk=extraction_id)
    if extraction.status != CVExtraction.Status.PENDING:
        return {"status": extraction.status}
    try:
        text, truncated = read_text(extraction.document, storage.read_bytes(extraction.document))
    except Unreadable:
        return _fail(extraction, "cv_unreadable")
    extraction.raw_text, extraction.truncated = text, truncated
    extraction.save(update_fields=["raw_text", "truncated", "updated_at"])
    jobs.progress(job, 30)
    role = extraction.role
    try:
        result = ai.structured(
            *MAP,
            f"ai/profile_suggestion.{role}.v1",
            user=extraction.user,
            input={"role": role, "fields": suggestions.field_meanings(role), "truncated": truncated},
            data_blocks=[{"source": "cv.text", "content": text}],
        )
    except DomainError as exc:
        if exc.code == "ai_unavailable" and job.attempts < MAX_ATTEMPTS:
            raise jobs.Retryable("AI unavailable") from exc
        return _fail(extraction, exc.code if exc.code in (*AI_FAILURES, "ai_unavailable") else "ai_unavailable")
    jobs.progress(job, 90)
    output = result.output if isinstance(result.output, dict) else {}
    cleaned = suggestions.clean(role, output.get("suggested_fields"))
    if "links" in suggestions.suggestion_fields(role):
        extracted_links = extract_links(text)
        if extracted_links:
            merged_links = {**extracted_links, **(cleaned.get("links") or {})}
            cleaned["links"] = suggestions.clean(role, {"links": merged_links}).get("links", merged_links)
    extraction.suggested_fields = cleaned
    for name, value in ai.label_fields(result).items():
        setattr(extraction, name, value)
    extraction.status = CVExtraction.Status.EXTRACTED
    extraction.save()
    return {"status": "extracted"}


def get_owned(user: User, extraction_id: Any) -> CVExtraction:
    try:
        row = CVExtraction.objects.filter(pk=extraction_id, user=user).first()
    except (ValueError, TypeError, ValidationError):  # a malformed id is a 404, never a 500
        row = None
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    return row


def view(user: User, row: CVExtraction) -> dict[str, Any]:
    current = profiles.get_profile(user).profile
    diff = {
        name: {"current": current.get(name), "suggested": value}
        for name, value in row.suggested_fields.items()
        if current.get(name) != value
    }
    return {
        "id": str(row.pk),
        "document_id": str(row.document_id),
        "status": row.status,
        "error_code": row.error_code,
        "truncated": row.truncated,
        "suggested_fields": row.suggested_fields,
        "diff": diff,
        "accepted_fields": row.accepted_fields,
        "ai_generated": True,
        "ai_model": row.ai_model,
        "ai_prompt_version": row.ai_prompt_version,
        "created_at": row.created_at,
    }


def apply(user: User, extraction_id: Any, accepted: Any) -> profiles.ProfileView:
    """Save only what the user accepted (possibly edited), with the same rules as `PATCH /onboarding/profile`."""
    row = get_owned(user, extraction_id)
    if row.status == CVExtraction.Status.APPLIED:
        raise DomainError("cv_already_applied", "These suggestions were already applied.", 409)
    if row.status != CVExtraction.Status.EXTRACTED:
        raise DomainError("cv_not_ready", "The CV has not been read yet.", 409, {"status": row.status})
    allowed = set(suggestions.suggestion_fields(profiles.role_of(user)))
    if not isinstance(accepted, dict) or not accepted or not set(accepted) <= allowed:
        bad = sorted(set(accepted) - allowed) if isinstance(accepted, dict) else []
        fields = {name: ["This field can't be filled from a CV."] for name in bad} or {
            "accepted": ["Send at least one field to apply."]
        }
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": fields})
    with transaction.atomic():
        row = CVExtraction.objects.select_for_update().get(pk=row.pk)
        if row.status != CVExtraction.Status.EXTRACTED:
            raise DomainError("cv_already_applied", "These suggestions were already applied.", 409)
        result = profiles.update_profile(user, dict(accepted), actor=user, source="cv")
        row.accepted_fields = dict(accepted)
        row.status = CVExtraction.Status.APPLIED
        row.applied_at = timezone.now()
        row.save(update_fields=["accepted_fields", "status", "applied_at", "updated_at"])
    return result


def allowed_upload_kinds(user: User) -> tuple[str, ...]:
    kinds = ("cv", "id_front", "id_back", "selfie")
    return tuple(k for k in kinds if not (k == "cv" and user.role == Role.ENGINEER))
