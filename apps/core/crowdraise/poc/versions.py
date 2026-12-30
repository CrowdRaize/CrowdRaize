"""Single immutable version creation, listing, undo, rollback copy, and purge service (POC-F05)."""

from __future__ import annotations

import builtins
import copy
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import structlog
from django.db import transaction
from django.db.models import Max, QuerySet
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.platform.errors import DomainError
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.models import EditSource, PocSite, PocSpecVersion

logger = structlog.get_logger(__name__)

VersionCheckerFn = Callable[[dict[str, Any], PocSite], dict[str, Any] | None]
ExpiryRecomputerFn = Callable[[PocSite], None]

_checkers: builtins.list[VersionCheckerFn] = []
_expiry_recomputer: ExpiryRecomputerFn | None = None

_AI_SOURCES = frozenset(
    {
        EditSource.AI_GENERATE,
        EditSource.CACHE_HIT,
        EditSource.CHAT_PATCH,
        EditSource.UPGRADE,
    }
)


def register_checker(fn: VersionCheckerFn) -> None:
    """Register a version checker run on every created version (POC-F15)."""
    if fn not in _checkers:
        _checkers.append(fn)


def clear_checkers() -> None:
    _checkers.clear()


def register_expiry_recomputer(fn: ExpiryRecomputerFn | None) -> None:
    """Register POC-F10's expiry recomputation callback."""
    global _expiry_recomputer  # noqa: PLW0603
    _expiry_recomputer = fn


def run_checkers(spec_data: dict[str, Any], poc: PocSite) -> dict[str, Any] | None:
    """Run registered version checkers in order; return first non-None report, never raising."""
    for fn in _checkers:
        try:
            report = fn(spec_data, poc)
        except Exception:
            logger.exception("poc.checker_failed", poc_id=poc.poc_id)
            return None
        if report is not None:
            return report
    return None


def create(
    poc: PocSite,
    spec: dict[str, Any],
    source: str,
    parent: PocSpecVersion | int | None,
    actor: User | None,
    patch: builtins.list[dict[str, Any]] | None = None,
    *,
    ai_meta: dict[str, Any] | None = None,
    cache_key: str = "",
    check_report: dict[str, Any] | None = None,
    base_version: int | None = None,
) -> PocSpecVersion:
    """Validate and insert a new immutable `PocSpecVersion` under a `PocSite` row lock."""
    if source not in EditSource.values:
        raise ValueError(f"Unknown edit_source {source!r}.")

    # Validate before acquiring/writing so malformed specs fail fast and never persist.
    poc_spec.validate_or_raise(spec)

    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        if locked_poc.purged_at is not None:
            raise DomainError("poc_purged", "This PoC's versions have been purged after expiry.", 410)

        max_ver = int(PocSpecVersion.objects.filter(poc=locked_poc).aggregate(m=Max("version"))["m"] or 0)
        if base_version is not None and base_version != max_ver:
            raise DomainError(
                "stale_base_version",
                "A newer version exists. Reload and try again.",
                409,
                {"latest_version": max_ver},
            )

        computed_report = check_report if check_report is not None else run_checkers(spec, locked_poc)

        next_ver = max_ver + 1
        parent_num = (
            parent.version if isinstance(parent, PocSpecVersion) else (int(parent) if parent is not None else None)
        )

        meta = ai_meta or {}
        if "ai_generated" in meta:
            ai_generated = bool(meta["ai_generated"])
        else:
            ai_generated = source in _AI_SOURCES

        ver = PocSpecVersion.objects.create(
            poc=locked_poc,
            version=next_ver,
            parent_version=parent_num,
            spec=copy.deepcopy(spec),
            edit_source=source,
            patch=copy.deepcopy(patch) if patch is not None else None,
            cache_key=cache_key,
            created_by=actor,
            ai_model=str(meta.get("ai_model", "")),
            ai_prompt_version=str(meta.get("ai_prompt_version", "")),
            ai_generated=ai_generated,
            check_report=computed_report,
        )

        now = timezone.now()
        locked_poc.last_edited_at = now
        if _expiry_recomputer is not None:
            _expiry_recomputer(locked_poc)
        else:
            if locked_poc.published_at is None:
                locked_poc.expires_at = now + timedelta(days=90)
            locked_poc.save(update_fields=["last_edited_at", "expires_at", "updated_at"])

        events.emit(
            "poc.version_created",
            {
                "poc_id": locked_poc.poc_id,
                "version": ver.version,
                "edit_source": ver.edit_source,
            },
            dedupe_key=f"poc-version:{locked_poc.pk}:{ver.version}",
        )
        audit.record(
            actor=actor,
            action="poc.version_created",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={
                "version": ver.version,
                "edit_source": ver.edit_source,
            },
        )

    poc.last_edited_at = locked_poc.last_edited_at
    poc.expires_at = locked_poc.expires_at
    return ver


def latest(poc: PocSite) -> PocSpecVersion | None:
    """Return the highest-numbered version of `poc`, or `None` if none exist."""
    return PocSpecVersion.objects.filter(poc=poc).select_related("created_by").order_by("-version").first()


def get(poc: PocSite, n: int) -> PocSpecVersion:
    """Return version `n` of `poc` or raise 404 `not_found`."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise DomainError("not_found", "Not found.", 404)
    ver = PocSpecVersion.objects.filter(poc=poc, version=n).select_related("created_by").first()
    if ver is None:
        raise DomainError("not_found", "Not found.", 404)
    return ver


def list_queryset(poc: PocSite) -> QuerySet[PocSpecVersion]:
    """Return versions of `poc` ordered newest-first for cursor pagination."""
    return PocSpecVersion.objects.filter(poc=poc).select_related("created_by").order_by("-version")


def list(  # noqa: A001 - public service name specified by POC-F05
    poc: PocSite,
    cursor: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """List versions of `poc` newest-first with simple integer-encoded cursor support."""
    if not 1 <= limit <= 100:
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"limit": ["Must be 1 to 100."]}})
    qs = list_queryset(poc)
    if cursor:
        try:
            before_v = int(cursor)
        except ValueError:
            raise DomainError("invalid_cursor", "The cursor is invalid or has expired.", 400) from None
        qs = qs.filter(version__lt=before_v)
    items = [*qs[: limit + 1]]
    has_more = len(items) > limit
    page = items[:limit]
    next_cursor = str(page[-1].version) if has_more and page else None
    return {
        "results": [serialize_version_summary(v, poc=poc) for v in page],
        "next_cursor": next_cursor,
    }


def undo(poc: PocSite, actor: User, *, base_version: int | None = None) -> PocSpecVersion:
    """Create a new version copying the parent of the latest version (`parent_version = latest.version`, POC-D4)."""
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).get(pk=poc.pk)
        if locked_poc.purged_at is not None:
            raise DomainError("poc_purged", "This PoC's versions have been purged after expiry.", 410)
        latest_ver = latest(locked_poc)
        if latest_ver is None:
            raise DomainError("nothing_to_undo", "There is nothing to undo.", 409)
        if base_version is not None and base_version != latest_ver.version:
            raise DomainError(
                "stale_base_version",
                "A newer version exists. Reload and try again.",
                409,
                {"latest_version": latest_ver.version},
            )
        if latest_ver.parent_version is None:
            raise DomainError("nothing_to_undo", "There is nothing to undo.", 409)
        parent_ver = get(locked_poc, latest_ver.parent_version)
        return create(
            locked_poc,
            copy.deepcopy(parent_ver.spec),
            EditSource.UNDO,
            latest_ver,
            actor,
            base_version=latest_ver.version,
        )


def rollback_copy(poc: PocSite, target_version: PocSpecVersion | int, actor: User) -> PocSpecVersion:
    """Create a new version copying `target_version` with `edit_source='rollback'` (POC-D3)."""
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).get(pk=poc.pk)
        if locked_poc.purged_at is not None:
            raise DomainError("poc_purged", "This PoC's versions have been purged after expiry.", 410)
        target = target_version if isinstance(target_version, PocSpecVersion) else get(locked_poc, int(target_version))
        return create(
            locked_poc,
            copy.deepcopy(target.spec),
            EditSource.ROLLBACK,
            target.version,
            actor,
        )


def purge(poc: PocSite, *, actor: User | None = None) -> None:
    """Purge all stored versions (and chat edits, once present) of an expired PoC."""
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).get(pk=poc.pk)
        if hasattr(locked_poc, "chat_edits"):
            locked_poc.chat_edits.all().delete()
        now = timezone.now()
        locked_poc.live_version = None
        locked_poc.purged_at = now
        locked_poc.save(update_fields=["live_version", "purged_at", "updated_at"])
        PocSpecVersion.objects.filter(poc=locked_poc)._purge_delete()
        audit.record(
            actor=actor,
            action="poc.purged",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id},
        )


def set_check_report(version: PocSpecVersion, report: dict[str, Any] | None) -> None:
    """Narrow immutability exception (POC-F15): update only `check_report` on an existing version."""
    PocSpecVersion.objects.filter(pk=version.pk)._update_check_report_only(report)
    version.check_report = report


def serialize_version_summary(ver: PocSpecVersion, *, poc: PocSite) -> dict[str, Any]:
    check_status: str | None = None
    if isinstance(ver.check_report, dict) and isinstance(ver.check_report.get("status"), str):
        check_status = ver.check_report["status"]
    created_by_name: str | None = None
    if ver.created_by is not None and ver.created_by.full_name:
        created_by_name = ver.created_by.full_name
    return {
        "version": ver.version,
        "parent_version": ver.parent_version,
        "edit_source": ver.edit_source,
        "ai_generated": ver.ai_generated,
        "created_by_name": created_by_name,
        "created_at": ver.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "check_status": check_status,
        "is_live": poc.live_version_id == ver.pk,
    }


def serialize_version_detail(ver: PocSpecVersion, *, poc: PocSite) -> dict[str, Any]:
    summary = serialize_version_summary(ver, poc=poc)
    return {
        **summary,
        "ai_model": ver.ai_model,
        "ai_prompt_version": ver.ai_prompt_version,
        "spec": ver.spec,
        "patch": ver.patch,
        "check_report": ver.check_report,
    }
