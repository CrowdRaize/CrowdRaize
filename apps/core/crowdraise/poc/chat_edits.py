"""Patch-only AI chat edits service (POC-F09)."""

from __future__ import annotations

import copy
import json
import re
import uuid
from datetime import timedelta
from typing import Any

import jsonpatch
import jsonpointer
import structlog
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.notifications import services as notifications
from crowdraise.platform import ai
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable
from crowdraise.poc import members, previews, quotas, templates, versions, visual
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.models import (
    ChatEditStatus,
    EditSource,
    PocChatEdit,
    PocSite,
    PocSpecVersion,
)

logger = structlog.get_logger(__name__)

CHAT_PATCH_TASK = "poc_chat_patch"
CHAT_PATCH_PROMPT_ID = "poc_chat_patch"
CHAT_PATCH_PROMPT_VERSION = "v1"
CHAT_PATCH_SCHEMA_ID = "ai/poc_chat_patch.v1"
CHAT_PATCH_TOKEN_BUDGET = 6000

MAX_INSTRUCTION_CHARS = 1000
MAX_CHAT_PATCH_OPS = 40
MAX_CHAT_PATCH_BYTES = 30 * 1024
ALLOWED_CHAT_OPS = frozenset({"add", "remove", "replace", "move"})
FORBIDDEN_PATH_PREFIXES = ("/schema_version", "/template", "/currency")
PREVIEW_TTL_MINUTES = 30
MAX_SPEC_PROMPT_CHARS = 16_000
DIFF_VALUE_MAX_CHARS = 300
MAX_STORED_ERRORS = 10

_WORD_RE = re.compile(r"[a-z0-9_]{3,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "make",
        "add",
        "change",
        "update",
        "edit",
        "page",
        "please",
        "more",
        "less",
        "new",
    }
)


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _truncate_value(value: Any, limit: int = DIFF_VALUE_MAX_CHARS) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= limit else value[: limit - 1] + "…"
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return raw if len(raw) <= limit else raw[: limit - 1] + "…"


def _resolve_pointer_safe(doc: Any, path: str) -> Any:
    try:
        return jsonpointer.resolve_pointer(doc, path)
    except Exception:
        return None


def compute_diff(
    before_spec: dict[str, Any],
    after_spec: dict[str, Any],
    patch: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build a compact diff list with values truncated to 300 characters."""
    entries: list[dict[str, Any]] = []
    for op_item in patch:
        op = str(op_item.get("op", ""))
        path = str(op_item.get("path", ""))
        before = None if op == "add" else _resolve_pointer_safe(before_spec, path)
        after = None if op == "remove" else _resolve_pointer_safe(after_spec, path)
        if op == "add" and after is None and "value" in op_item:
            after = op_item["value"]
        entries.append(
            {
                "op": op,
                "path": path,
                "before": _truncate_value(before),
                "after": _truncate_value(after),
            }
        )
    return entries


def _keyword_score(text: str, keywords: set[str]) -> int:
    if not keywords:
        return 0
    lowered = text.lower()
    return sum(1 for kw in keywords if kw in lowered)


def slice_spec_for_prompt(spec_data: dict[str, Any], instruction: str) -> tuple[str, bool]:
    """Return compact JSON for the prompt, slicing large specs (>16k chars) by keyword overlap."""
    full_json = json.dumps(spec_data, separators=(",", ":"), ensure_ascii=False)
    if len(full_json) <= MAX_SPEC_PROMPT_CHARS:
        return full_json, False

    keywords = {w for w in _WORD_RE.findall(instruction.lower()) if w not in _STOPWORDS}

    raw_pages = spec_data.get("pages")
    pages: list[Any] = raw_pages if isinstance(raw_pages, list) else []
    raw_entities = spec_data.get("entities")
    entities: list[Any] = raw_entities if isinstance(raw_entities, list) else []
    raw_flows = spec_data.get("flows")
    flows: list[Any] = raw_flows if isinstance(raw_flows, list) else []

    def _pick_top(items: list[Any], limit: int = 3) -> list[dict[str, Any]]:
        scored: list[tuple[int, int, Any]] = []
        for idx, item in enumerate(items):
            blob = json.dumps(item, separators=(",", ":"), ensure_ascii=False)
            scored.append((_keyword_score(blob, keywords), -idx, {"index": idx, "item": item}))
        scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [entry for _, _, entry in scored[:limit]]

    sliced: dict[str, Any] = {
        "schema_version": spec_data.get("schema_version"),
        "template": spec_data.get("template"),
        "currency": spec_data.get("currency"),
        "branding": spec_data.get("branding"),
        "pages_index": [
            {"index": i, "key": p.get("key"), "type": p.get("type"), "title": p.get("title")}
            for i, p in enumerate(pages)
            if isinstance(p, dict)
        ],
        "entities_index": [
            {"index": i, "key": e.get("key"), "label": e.get("label")}
            for i, e in enumerate(entities)
            if isinstance(e, dict)
        ],
        "flows_index": [
            {"index": i, "key": f.get("key"), "label": f.get("label")}
            for i, f in enumerate(flows)
            if isinstance(f, dict)
        ],
        "selected_pages": _pick_top(pages, 3),
        "selected_entities": _pick_top(entities, 3),
        "selected_flows": _pick_top(flows, 3),
    }

    encoded = json.dumps(sliced, separators=(",", ":"), ensure_ascii=False)
    # If selected sections are still over budget, trim selected_flows -> selected_entities -> selected_pages
    for section in ("selected_flows", "selected_entities", "selected_pages"):
        while len(encoded) > MAX_SPEC_PROMPT_CHARS and sliced[section]:
            sliced[section].pop()
            encoded = json.dumps(sliced, separators=(",", ":"), ensure_ascii=False)
    if len(encoded) > MAX_SPEC_PROMPT_CHARS:
        encoded = encoded[:MAX_SPEC_PROMPT_CHARS]
    return encoded, True


def _validate_patch_envelope(patch: Any) -> list[dict[str, str]]:
    """Enforce chat-patch op count, byte size, allowed ops, and forbidden paths."""
    errors: list[dict[str, str]] = []
    if not isinstance(patch, list):
        return [{"code": "patch_invalid", "path": "", "message": "Patch must be a JSON array."}]
    if len(patch) == 0:
        return [{"code": "patch_empty", "path": "", "message": "Patch contained no operations."}]
    if len(patch) > MAX_CHAT_PATCH_OPS:
        return [
            {
                "code": "patch_too_large",
                "path": "",
                "message": f"Patch exceeds maximum of {MAX_CHAT_PATCH_OPS} operations.",
            }
        ]
    raw_bytes = len(json.dumps(patch, separators=(",", ":")).encode("utf-8"))
    if raw_bytes > MAX_CHAT_PATCH_BYTES:
        return [
            {
                "code": "patch_too_large",
                "path": "",
                "message": f"Patch exceeds maximum size of {MAX_CHAT_PATCH_BYTES} bytes.",
            }
        ]

    for idx, op_obj in enumerate(patch):
        if not isinstance(op_obj, dict):
            errors.append({"code": "patch_invalid", "path": f"/{idx}", "message": "Operation must be an object."})
            continue
        op = op_obj.get("op")
        path = op_obj.get("path")
        if op not in ALLOWED_CHAT_OPS:
            errors.append(
                {
                    "code": "op_not_allowed",
                    "path": str(path or f"/{idx}"),
                    "message": f"Operation {op!r} is not allowed in chat edits.",
                }
            )
            continue
        if not isinstance(path, str) or not path.startswith("/"):
            errors.append({"code": "patch_invalid", "path": f"/{idx}", "message": "Path must start with '/'."})
            continue
        for prefix in FORBIDDEN_PATH_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                errors.append(
                    {
                        "code": "forbidden_path",
                        "path": path,
                        "message": f"Path {prefix} cannot be modified by chat edits.",
                    }
                )
                break
        if op == "move":
            src = op_obj.get("from")
            if not isinstance(src, str) or not src.startswith("/"):
                errors.append({"code": "patch_invalid", "path": path, "message": "Move requires a valid 'from' path."})
            else:
                for prefix in FORBIDDEN_PATH_PREFIXES:
                    if src == prefix or src.startswith(prefix + "/"):
                        errors.append(
                            {
                                "code": "forbidden_path",
                                "path": src,
                                "message": f"Path {prefix} cannot be moved by chat edits.",
                            }
                        )
                        break
    return errors


def _format_actor_name(user: User) -> str:
    full = getattr(user, "full_name", "") or ""
    if isinstance(full, str) and full.strip():
        return full.strip()
    email = getattr(user, "email", "") or "A team member"
    return str(email).split("@", 1)[0]


def create_preview(
    poc: PocSite,
    user: User,
    instruction: str,
    base_version: int,
) -> dict[str, Any]:
    """Generate and validate a patch-only AI chat edit preview without creating a version."""
    cleaned = instruction.strip() if isinstance(instruction, str) else ""
    if not cleaned or len(cleaned) > MAX_INSTRUCTION_CHARS:
        raise DomainError(
            "validation_error",
            f"Instruction must be between 1 and {MAX_INSTRUCTION_CHARS} characters.",
            400,
            {"instruction": f"Must be 1..{MAX_INSTRUCTION_CHARS} characters."},
        )

    if poc.status in visual.NON_EDITABLE_STATUSES:
        raise DomainError("poc_not_editable", "This PoC cannot be edited in its current state.", 409)

    latest = versions.latest(poc)
    if latest is None or latest.version != base_version:
        raise DomainError(
            "stale_base_version",
            "The PoC has changed since you loaded it. Refresh and try again.",
            409,
            {"latest_version": latest.version if latest else None},
        )

    template = templates.get(poc.template)
    reservation = quotas.check_and_consume(user, poc, "ai_edit")

    spec_text, spec_sliced = slice_spec_for_prompt(latest.spec, cleaned)
    prompt_input: dict[str, Any] = {
        "template_key": template.key,
        "requirements": {
            "required_pages": template.required_pages,
            "required_flows": template.required_flows,
            "min_records": template.min_records,
            "required_personas": template.required_personas,
        },
        "spec_sliced": spec_sliced,
    }
    data_blocks = [
        {"source": "current_spec", "content": spec_text},
        {"source": "user_instruction", "content": cleaned},
    ]

    now = timezone.now()
    expires_at = now + timedelta(minutes=PREVIEW_TTL_MINUTES)

    try:
        ai_result = ai.structured(
            CHAT_PATCH_TASK,
            CHAT_PATCH_PROMPT_ID,
            CHAT_PATCH_PROMPT_VERSION,
            CHAT_PATCH_SCHEMA_ID,
            user=user,
            input=prompt_input,
            data_blocks=data_blocks,
            token_budget=CHAT_PATCH_TOKEN_BUDGET,
        )
    except AiPaused as exc:
        reservation.refund()
        raise DomainError("ai_paused", str(exc) or "AI editing is temporarily paused.", 503) from exc
    except (ProviderError, ProviderUnavailable):
        reservation.refund()
        raise
    except DomainError as exc:
        if exc.code in ("ai_paused", "ai_unavailable", "provider_unavailable"):
            reservation.refund()
            raise
        if exc.code == "ai_invalid_output":
            raw_errs = (exc.details or {}).get("errors") or [exc.message]
            err_list = [{"code": "schema", "path": "", "message": str(e)} for e in raw_errs[:MAX_STORED_ERRORS]]
            edit = PocChatEdit.objects.create(
                poc=poc,
                base_version=base_version,
                instruction=cleaned,
                patch=[],
                diff=[],
                status=ChatEditStatus.INVALID,
                charged_credit=reservation.charged_credit,
                created_by=user,
                errors=err_list,
                expires_at=expires_at,
                ai_model="",
                ai_prompt_version=f"{CHAT_PATCH_PROMPT_ID}@v{CHAT_PATCH_PROMPT_VERSION}",
            )
            raise DomainError(
                "chat_patch_invalid",
                "The AI edit could not be applied.",
                422,
                {"errors": err_list, "preview_id": str(edit.id)},
            ) from exc
        raise

    output = ai_result.output if isinstance(ai_result.output, dict) else {}
    raw_patch = output.get("patch")
    summary = str(output.get("summary") or "").strip()[:200]
    prompt_ver_label = f"{CHAT_PATCH_PROMPT_ID}@v{ai_result.prompt_version or CHAT_PATCH_PROMPT_VERSION}"

    # Declined request ("Cannot: ...")
    if isinstance(raw_patch, list) and len(raw_patch) == 0 and summary.startswith("Cannot:"):
        edit = PocChatEdit.objects.create(
            poc=poc,
            base_version=base_version,
            instruction=cleaned,
            summary=summary,
            patch=[],
            diff=[],
            status=ChatEditStatus.INVALID,
            charged_credit=reservation.charged_credit,
            created_by=user,
            errors=[{"code": "declined", "path": "", "message": summary}],
            expires_at=expires_at,
            ai_model=ai_result.model or "",
            ai_prompt_version=prompt_ver_label,
        )
        raise DomainError(
            "chat_request_declined",
            summary,
            422,
            {"summary": summary, "preview_id": str(edit.id)},
        )

    errors = _validate_patch_envelope(raw_patch)
    patch_ops: list[dict[str, Any]] = raw_patch if isinstance(raw_patch, list) else []
    patched_spec: dict[str, Any] | None = None

    if not errors:
        try:
            jp = jsonpatch.JsonPatch(patch_ops)
            candidate = jp.apply(copy.deepcopy(latest.spec), in_place=False)
            if not isinstance(candidate, dict):
                errors.append({"code": "patch_invalid", "path": "", "message": "Patched spec must be an object."})
            else:
                patched_spec = candidate
        except (jsonpatch.JsonPatchException, jsonpointer.JsonPointerException, ValueError, TypeError) as exc:
            errors.append({"code": "patch_invalid", "path": "", "message": str(exc)})

    if not errors and patched_spec is not None:
        # Validate any file:<uuid> references if present
        try:
            visual.validate_team_file_refs(poc, user, patched_spec)
        except DomainError as exc:
            errors.append({"code": exc.code, "path": "", "message": exc.message})

    if not errors and patched_spec is not None:
        spec_errors = poc_spec.validate_spec(patched_spec)
        if spec_errors:
            errors.extend(
                [{"code": e.code, "path": e.path, "message": e.message} for e in spec_errors[:MAX_STORED_ERRORS]]
            )

    if errors or patched_spec is None:
        trimmed_errors = errors[:MAX_STORED_ERRORS]
        edit = PocChatEdit.objects.create(
            poc=poc,
            base_version=base_version,
            instruction=cleaned,
            summary=summary,
            patch=raw_patch if isinstance(raw_patch, list) else [],
            diff=[],
            status=ChatEditStatus.INVALID,
            charged_credit=reservation.charged_credit,
            created_by=user,
            errors=trimmed_errors,
            expires_at=expires_at,
            ai_model=ai_result.model or "",
            ai_prompt_version=prompt_ver_label,
        )
        raise DomainError(
            "chat_patch_invalid",
            "The AI edit produced an invalid PoC spec.",
            422,
            {"errors": trimmed_errors, "preview_id": str(edit.id)},
        )

    # Run registered version checkers (hard failures are included in check_report for preview)
    check_report = versions.run_checkers(patched_spec, poc)
    diff = compute_diff(latest.spec, patched_spec, patch_ops)

    with transaction.atomic():
        edit = PocChatEdit.objects.create(
            poc=poc,
            base_version=base_version,
            instruction=cleaned,
            summary=summary,
            patch=patch_ops,
            diff=diff,
            status=ChatEditStatus.PREVIEWED,
            charged_credit=reservation.charged_credit,
            created_by=user,
            errors=None,
            expires_at=expires_at,
            ai_model=ai_result.model or "",
            ai_prompt_version=prompt_ver_label,
        )
        audit.record(
            action="poc.chat_previewed",
            actor=user,
            target_type="poc_chat_edit",
            target_id=edit.id,
            data={"poc_id": poc.poc_id, "base_version": base_version, "op_count": len(patch_ops)},
        )
        events.emit(
            "poc.edit_previewed",
            {"poc_id": poc.poc_id, "preview_id": str(edit.id)},
        )

    ref = f"c{edit.id.hex}"
    previews.create(poc, patched_spec, ref)
    link_info = previews.link(poc, user, ref)

    logger.info(
        "poc.chat_previewed",
        poc_id=poc.poc_id,
        preview_id=str(edit.id),
        base_version=base_version,
        op_count=len(patch_ops),
    )

    return {
        "preview_id": str(edit.id),
        "patch": patch_ops,
        "diff": diff,
        "summary": summary,
        "preview_url": link_info["url"],
        "expires_at": edit.expires_at.isoformat(),
        "base_version": base_version,
        "check_report": check_report,
    }


def accept_preview(poc: PocSite, user: User, preview_id: Any) -> PocSpecVersion:
    """Accept a pending chat preview and create version N+1 if base_version is still latest."""
    if not _is_uuid(preview_id):
        raise DomainError("not_found", "Not found.", 404)

    # First check expiry so expired status commits even when raising 410
    now = timezone.now()
    existing = PocChatEdit.objects.filter(pk=preview_id, poc=poc).first()
    if existing is None:
        raise DomainError("not_found", "Not found.", 404)
    if existing.status == ChatEditStatus.PREVIEWED and existing.expires_at <= now:
        PocChatEdit.objects.filter(pk=existing.pk, status=ChatEditStatus.PREVIEWED).update(
            status=ChatEditStatus.EXPIRED
        )
        raise DomainError("preview_expired", "This edit preview has expired.", 410)

    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        edit = PocChatEdit.objects.select_for_update().filter(pk=preview_id, poc=locked_poc).first()
        if edit is None:
            raise DomainError("not_found", "Not found.", 404)

        if locked_poc.status in visual.NON_EDITABLE_STATUSES:
            raise DomainError("poc_not_editable", "This PoC cannot be edited in its current state.", 409)

        if edit.status != ChatEditStatus.PREVIEWED:
            raise DomainError("preview_not_pending", "This edit preview is no longer pending.", 409)

        if edit.expires_at <= now:
            raise DomainError("preview_expired", "This edit preview has expired.", 410)

        latest = versions.latest(locked_poc)
        if latest is None or latest.version != edit.base_version:
            raise DomainError(
                "stale_base_version",
                "The PoC has changed since this preview was created.",
                409,
                {"latest_version": latest.version if latest else None},
            )

        try:
            patched_spec = jsonpatch.JsonPatch(edit.patch).apply(copy.deepcopy(latest.spec), in_place=False)
        except (jsonpatch.JsonPatchException, jsonpointer.JsonPointerException, ValueError, TypeError) as exc:
            raise DomainError("patch_invalid", str(exc), 422) from exc

        visual.validate_team_file_refs(locked_poc, user, patched_spec)
        poc_spec.validate_or_raise(patched_spec)

        new_ver = versions.create(
            locked_poc,
            patched_spec,
            EditSource.CHAT_PATCH,
            latest,
            user,
            patch=edit.patch,
            ai_meta={
                "ai_model": edit.ai_model,
                "ai_prompt_version": edit.ai_prompt_version,
                "ai_generated": True,
            },
        )

        edit.status = ChatEditStatus.ACCEPTED
        edit.resulting_version = new_ver.version
        edit.save(update_fields=["status", "resulting_version", "updated_at"])

        by_owner = members.is_owner(user, locked_poc.startup)
        audit.record(
            action="poc.chat_accepted",
            actor=user,
            target_type="poc_chat_edit",
            target_id=edit.id,
            data={"poc_id": locked_poc.poc_id, "version": new_ver.version, "by_owner": by_owner},
        )
        events.emit(
            "poc.edit_accepted",
            {"poc_id": locked_poc.poc_id, "version": new_ver.version, "by_owner": by_owner},
        )

        if not by_owner:
            actor_name = _format_actor_name(user)
            notifications.notify(
                locked_poc.startup.owner_id,
                "poc.edit_accepted",
                body=f"{actor_name} accepted an AI edit on your PoC.",
                path=f"/startups/{locked_poc.startup_id}/poc",
                dedupe_key=f"poc-edit:{edit.id}",
            )

    return new_ver


def reject_preview(poc: PocSite, user: User, preview_id: Any) -> dict[str, str]:
    """Reject a pending chat preview (idempotent if already rejected)."""
    if not _is_uuid(preview_id):
        raise DomainError("not_found", "Not found.", 404)

    with transaction.atomic():
        edit = PocChatEdit.objects.select_for_update().filter(pk=preview_id, poc=poc).first()
        if edit is None:
            raise DomainError("not_found", "Not found.", 404)
        if edit.status == ChatEditStatus.REJECTED:
            return {"status": ChatEditStatus.REJECTED}
        if edit.status != ChatEditStatus.PREVIEWED:
            raise DomainError("preview_not_pending", "This edit preview is no longer pending.", 409)

        edit.status = ChatEditStatus.REJECTED
        edit.save(update_fields=["status", "updated_at"])
        audit.record(
            action="poc.chat_rejected",
            actor=user,
            target_type="poc_chat_edit",
            target_id=edit.id,
            data={"poc_id": poc.poc_id},
        )
        events.emit(
            "poc.edit_rejected",
            {"poc_id": poc.poc_id, "preview_id": str(edit.id)},
        )

    return {"status": ChatEditStatus.REJECTED}


def list_queryset(poc: PocSite, *, status: str | None = None) -> QuerySet[PocChatEdit]:
    """Return chat edits for `poc`, newest first, optionally filtered by status."""
    qs = PocChatEdit.objects.filter(poc=poc).order_by("-created_at", "-id")
    if status:
        qs = qs.filter(status=status)
    return qs


def expire_chat_previews() -> int:
    """Mark all pending previews past `expires_at` as expired."""
    return PocChatEdit.objects.filter(
        status=ChatEditStatus.PREVIEWED,
        expires_at__lte=timezone.now(),
    ).update(status=ChatEditStatus.EXPIRED)
