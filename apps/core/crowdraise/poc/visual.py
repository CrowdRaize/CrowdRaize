"""Visual edits service applying allow-listed RFC 6902 JSON Patches without AI (POC-F08)."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

import jsonpatch
from django.db import transaction

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.platform.errors import DomainError
from crowdraise.poc import members, templates, versions, visual_paths
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocSpecVersion

MAX_VISUAL_OPS = 200
MAX_VISUAL_PATCH_BYTES = 200 * 1024
NON_EDITABLE_STATUSES = frozenset({PocSiteStatus.GENERATING, PocSiteStatus.TAKEN_DOWN, PocSiteStatus.EXPIRED})
_FILE_REF_RE = re.compile(r"^file:([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")


def collect_file_refs(spec_data: dict[str, Any]) -> list[str]:
    """Collect all `file:<uuid>` document IDs referenced in branding.logo, image blocks, or image sample values."""
    refs: list[str] = []
    seen: set[str] = set()

    def _add_if_file(val: Any) -> None:
        if isinstance(val, str):
            m = _FILE_REF_RE.fullmatch(val)
            if m and m.group(1) not in seen:
                seen.add(m.group(1))
                refs.append(m.group(1))

    logo = (spec_data.get("branding") or {}).get("logo")
    if isinstance(logo, dict) and logo.get("kind") == "image":
        _add_if_file(logo.get("ref"))

    for page in spec_data.get("pages") or []:
        if not isinstance(page, dict):
            continue
        for block in page.get("blocks") or []:
            if isinstance(block, dict) and block.get("type") == "image":
                _add_if_file(block.get("src"))

    image_fields_by_ent: dict[str, set[str]] = {}
    for ent in spec_data.get("entities") or []:
        if not isinstance(ent, dict) or not isinstance(ent.get("key"), str):
            continue
        img_f = {
            str(f["key"])
            for f in (ent.get("fields") or [])
            if isinstance(f, dict) and f.get("type") == "image" and isinstance(f.get("key"), str)
        }
        if img_f:
            image_fields_by_ent[ent["key"]] = img_f

    sample_data = spec_data.get("sample_data")
    if isinstance(sample_data, dict):
        for ent_key, img_fields in image_fields_by_ent.items():
            for rec in sample_data.get(ent_key) or []:
                if isinstance(rec, dict):
                    for fk in img_fields:
                        _add_if_file(rec.get(fk))

    return refs


def validate_team_file_refs(poc: PocSite, user: User, spec_data: dict[str, Any]) -> None:
    """Verify every `file:<uuid>` in `spec_data` belongs to the acting user or a team member and is clean."""
    file_ids = collect_file_refs(spec_data)
    if not file_ids:
        return
    allowed_owners = set(members.team_ids(poc.startup))
    allowed_owners.add(user.pk)
    for fid in file_ids:
        doc = Document.objects.filter(pk=fid, deleted_at__isnull=True).select_related("owner").first()
        if doc is None or doc.owner_id not in allowed_owners:
            raise DomainError(
                "file_not_allowed",
                "Referenced file was not found or does not belong to your startup team.",
                422,
                {"file_id": fid},
            )
        storage.require_clean(doc.pk, doc.owner)


def apply(
    poc: PocSite,
    user: User,
    patch: list[dict[str, Any]],
    base_version: int,
) -> PocSpecVersion:
    """Apply an allow-listed RFC 6902 visual patch to the latest draft of `poc`."""
    if not isinstance(patch, list) or len(patch) == 0:
        raise DomainError(
            "validation_error",
            "Invalid input.",
            400,
            {"fields": {"patch": ["Patch must be a non-empty list of operations."]}},
        )
    if len(patch) > MAX_VISUAL_OPS:
        raise DomainError(
            "validation_error",
            "Invalid input.",
            400,
            {"fields": {"patch": [f"At most {MAX_VISUAL_OPS} operations are allowed per visual edit."]}},
        )
    raw_bytes = json.dumps(patch, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(raw_bytes) > MAX_VISUAL_PATCH_BYTES:
        raise DomainError(
            "validation_error",
            "Invalid input.",
            400,
            {"fields": {"patch": ["Patch exceeds 200 KB limit."]}},
        )

    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        if locked_poc.status in NON_EDITABLE_STATUSES:
            raise DomainError(
                "poc_not_editable",
                "This PoC cannot be edited in its current status.",
                409,
                {"status": locked_poc.status},
            )

        latest = versions.latest(locked_poc)
        if latest is None or latest.version != base_version:
            raise DomainError(
                "stale_base_version",
                "A newer version exists. Reload and try again.",
                409,
                {"latest_version": latest.version if latest is not None else 0},
            )

        try:
            template = templates.get(locked_poc.template)
        except DomainError:
            template = None

        violations = visual_paths.check_patch(patch, latest.spec, template)
        if violations:
            raise DomainError(
                "path_not_allowed",
                "One or more patch operations target paths not allowed for visual edits.",
                422,
                {"paths": [v.path for v in violations[:10]]},
            )

        try:
            patched_spec = jsonpatch.apply_patch(copy.deepcopy(latest.spec), patch, in_place=False)
        except (jsonpatch.JsonPatchException, jsonpatch.JsonPointerException) as exc:
            raise DomainError("patch_invalid", str(exc), 422) from None

        if not isinstance(patched_spec, dict):
            raise DomainError("patch_invalid", "Patched spec must be a JSON object.", 422)

        min_violations = visual_paths.check_min_records_after_apply(patch, patched_spec, template)
        if min_violations:
            raise DomainError(
                "path_not_allowed",
                "Cannot remove sample records below the template minimum.",
                422,
                {"paths": [v.path for v in min_violations[:10]], "reason": "below_min_records"},
            )

        poc_spec.validate_or_raise(patched_spec)
        validate_team_file_refs(locked_poc, user, patched_spec)

        new_ver = versions.create(
            locked_poc,
            patched_spec,
            EditSource.VISUAL,
            latest,
            user,
            patch=patch,
            ai_meta={
                "ai_generated": latest.ai_generated,
                "ai_model": latest.ai_model,
                "ai_prompt_version": latest.ai_prompt_version,
            },
            base_version=base_version,
        )
        audit.record(
            actor=user,
            action="poc.visual_edit",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"version": new_ver.version, "op_count": len(patch)},
        )
    return new_ver
