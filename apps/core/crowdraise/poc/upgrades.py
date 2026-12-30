"""PoC upgrade tier service behind UPGRADE_TIER_ENABLED feature flag (POC-F12)."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.files import s3
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.notifications import services as notifications
from crowdraise.platform import ai
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable
from crowdraise.poc import containers, quotas, runtime_client, versions
from crowdraise.poc.models import (
    PocSite,
    PocSiteStatus,
    PocTier,
    PocUpgrade,
    UpgradeGate,
    UpgradeStatus,
)

logger = structlog.get_logger(__name__)

UPGRADE_FLAG = "UPGRADE_TIER_ENABLED"
UPGRADE_CODEGEN_TASK = "poc_upgrade_codegen"
UPGRADE_CODEGEN_PROMPT_ID = "poc_upgrade_codegen"
UPGRADE_CODEGEN_PROMPT_VERSION = "v1"
UPGRADE_CODEGEN_SCHEMA_ID = "ai/poc_upgrade_code.v1"

ACTIVE_UPGRADE_STATUSES = frozenset(
    {
        UpgradeStatus.REQUESTED,
        UpgradeStatus.APPROVED,
        UpgradeStatus.BUILDING,
        UpgradeStatus.RUNNING,
        UpgradeStatus.SCALED_TO_ZERO,
    }
)
RUNNING_UPGRADE_STATUSES = frozenset({UpgradeStatus.RUNNING, UpgradeStatus.SCALED_TO_ZERO})
NON_UPGRADABLE_POC_STATUSES = frozenset({PocSiteStatus.GENERATING, PocSiteStatus.TAKEN_DOWN, PocSiteStatus.EXPIRED})

MAX_UPGRADES_PER_USER_MONTH = 3
UPGRADE_LIFETIME_DAYS = 7
IDLE_SCALE_MINUTES = 15

MAX_BUNDLE_FILES = 40
MAX_BUNDLE_BYTES = 300 * 1024
ALLOWED_EXTENSIONS = frozenset({".py", ".html", ".js", ".css", ".json", ".txt", ".svg"})
DENIED_IMPORTS = frozenset(
    {
        "subprocess",
        "socket",
        "requests",
        "httpx",
        "urllib",
        "http.client",
        "ftplib",
        "smtplib",
        "ctypes",
        "multiprocessing",
    }
)
DENIED_CALLS = frozenset({"eval", "exec", "__import__"})


class ScannerUnavailableError(Exception):
    """Raised when bandit is unavailable so the build job fails closed."""


def is_flag_enabled() -> bool:
    return bool(platform_settings.get(UPGRADE_FLAG))


def require_flag() -> None:
    if not is_flag_enabled():
        raise DomainError(
            "feature_disabled",
            "The PoC upgrade tier is currently disabled.",
            403,
            {"flag": UPGRADE_FLAG},
        )


def upgrade_s3_key(poc_id: str) -> str:
    return f"poc-snapshots/{poc_id}/upgrade.json"


def _month_bounds(now: datetime) -> tuple[datetime, datetime]:
    utc = now.astimezone(UTC)
    start = datetime(utc.year, utc.month, 1, tzinfo=UTC)
    end = (
        datetime(utc.year + 1, 1, 1, tzinfo=UTC)
        if utc.month == 12
        else datetime(utc.year, utc.month + 1, 1, tzinfo=UTC)
    )
    return start, end


def _write_upgrade_config(poc_id: str, upstream_url: str, expires_at: datetime) -> None:
    payload = {
        "upstream_url": upstream_url,
        "expires_at": expires_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    s3.put(upgrade_s3_key(poc_id), raw, "application/json")


def _delete_upgrade_config(poc_id: str) -> None:
    s3.delete(upgrade_s3_key(poc_id))


def _safe_runtime_refresh(poc_id: str) -> None:
    try:
        runtime_client.refresh(poc_id)
    except Exception:
        logger.warning("poc.upgrade_refresh_failed", poc_id=poc_id, exc_info=True)


def _safe_destroy_container(container_ref: str) -> None:
    if not container_ref:
        return
    try:
        containers.get_provider().destroy(container_ref)
    except Exception:
        logger.warning("poc.upgrade_destroy_failed", container_ref=container_ref, exc_info=True)


def _scan_python_ast(path: str, content: str) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    try:
        tree = ast.parse(content, filename=path)
    except SyntaxError as exc:
        return [{"path": path, "rule": "syntax_error", "message": f"Syntax error: {exc.msg}"}]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod = alias.name
                top = mod.split(".", 1)[0]
                if mod in DENIED_IMPORTS or top in DENIED_IMPORTS:
                    findings.append({"path": path, "rule": "denied_import", "message": f"Disallowed import: {mod}"})
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            top = mod.split(".", 1)[0]
            if mod in DENIED_IMPORTS or top in DENIED_IMPORTS:
                findings.append({"path": path, "rule": "denied_import", "message": f"Disallowed import: {mod}"})
        elif isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "os" and node.attr in ("system", "environ"):
                findings.append(
                    {"path": path, "rule": "denied_os_access", "message": f"Disallowed os.{node.attr} usage"}
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in DENIED_CALLS:
                findings.append(
                    {"path": path, "rule": "denied_call", "message": f"Disallowed builtin call: {node.func.id}()"}
                )
            elif isinstance(node.func, ast.Name) and node.func.id == "open":
                # Check write mode outside /tmp
                mode_arg: str | None = None
                if (
                    len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    mode_arg = node.args[1].value
                for kw in node.keywords:
                    if kw.arg == "mode" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        mode_arg = kw.value.value
                if mode_arg and any(ch in mode_arg for ch in ("w", "a", "x", "+")):
                    target_path = (
                        node.args[0].value
                        if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                        else ""
                    )
                    if not target_path.startswith("/tmp/"):  # nosec B108 # noqa: S108 - checking allowed /tmp sandbox path
                        findings.append(
                            {
                                "path": path,
                                "rule": "denied_file_write",
                                "message": "File write outside /tmp is not allowed.",
                            }
                        )
    return findings


def _find_bandit_bin() -> str | None:
    found = shutil.which("bandit")
    if found:
        return found
    # Check alongside current Python interpreter (venv)
    candidate = Path(sys.executable).parent / "bandit"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def scan_bundle(files: list[dict[str, Any]]) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Validate bundle paths/sizes, static Python denylist, and `bandit -ll`."""
    findings: list[dict[str, str]] = []
    file_map: dict[str, str] = {}

    if not isinstance(files, list) or len(files) == 0:
        return {}, [{"path": "", "rule": "empty_bundle", "message": "Bundle contains no files."}]
    if len(files) > MAX_BUNDLE_FILES:
        return {}, [{"path": "", "rule": "too_many_files", "message": f"Bundle exceeds {MAX_BUNDLE_FILES} files."}]

    total_bytes = 0
    for item in files:
        if not isinstance(item, dict):
            findings.append({"path": "", "rule": "invalid_entry", "message": "File entry must be an object."})
            continue
        raw_path = str(item.get("path") or "")
        content = str(item.get("content") or "")
        if not raw_path or raw_path.startswith("/") or "\\" in raw_path or ".." in Path(raw_path).parts:
            findings.append(
                {"path": raw_path, "rule": "invalid_path", "message": "Path must be relative without '..'."}
            )
            continue
        ext = Path(raw_path).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            findings.append(
                {"path": raw_path, "rule": "disallowed_extension", "message": f"Extension {ext!r} not allowed."}
            )
            continue
        if raw_path in file_map:
            findings.append({"path": raw_path, "rule": "duplicate_path", "message": "Duplicate file path."})
            continue
        total_bytes += len(content.encode("utf-8"))
        if total_bytes > MAX_BUNDLE_BYTES:
            findings.append({"path": raw_path, "rule": "bundle_too_large", "message": "Bundle exceeds 300 KB."})
            break
        file_map[raw_path] = content

    if findings:
        return file_map, findings[:5]

    for fpath, content in file_map.items():
        if fpath.endswith(".py"):
            findings.extend(_scan_python_ast(fpath, content))

    if findings:
        return file_map, findings[:5]

    py_files = [p for p in file_map if p.endswith(".py")]
    if py_files:
        bandit_bin = _find_bandit_bin()
        if bandit_bin is None:
            raise ScannerUnavailableError("bandit executable not found.")
        with tempfile.TemporaryDirectory(prefix="poc-scan-") as tmpdir:
            root = Path(tmpdir)
            for fpath, content in file_map.items():
                dest = root / fpath
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
            proc = subprocess.run(  # noqa: S603 - fixed bandit invocation on temp dir
                [bandit_bin, "-ll", "-f", "json", "-q", "-r", tmpdir],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode not in (0, 1):
                raise ScannerUnavailableError(f"bandit failed with exit code {proc.returncode}")
            try:
                parsed = json.loads(proc.stdout or "{}")
            except json.JSONDecodeError as exc:
                raise ScannerUnavailableError("bandit produced invalid JSON.") from exc
            for res in parsed.get("results") or []:
                findings.append(
                    {
                        "path": str(res.get("filename", "")).replace(tmpdir + "/", ""),
                        "rule": str(res.get("test_id", "bandit")),
                        "message": str(res.get("issue_text", "Security issue detected")),
                    }
                )

    return file_map, findings[:5]


def _compute_bundle_sha256(file_map: dict[str, str]) -> str:
    h = hashlib.sha256()
    for path in sorted(file_map):
        h.update(path.encode("utf-8"))
        h.update(b"\x00")
        h.update(file_map[path].encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _has_hard_check_failures(ver: Any) -> bool:
    report = getattr(ver, "check_report", None)
    return isinstance(report, dict) and report.get("status") == "hard_fail"


def _enqueue_build_job(upgrade: PocUpgrade, actor: User) -> Job:
    return job_services.start(
        "poc.upgrade_build",
        owner=actor,
        target=("poc_upgrade", upgrade.pk),
        params={"upgrade_id": str(upgrade.pk)},
    )


def request_upgrade(poc: PocSite, user: User, *, base_version: int | None = None) -> dict[str, Any]:
    """Create a PoC upgrade request (credit gate if charging on + spender registered, else admin approval)."""
    require_flag()

    if poc.status in NON_UPGRADABLE_POC_STATUSES:
        raise DomainError("poc_not_upgradable", "This PoC cannot be upgraded in its current state.", 409)

    if base_version is not None:
        target_ver = versions.get(poc, base_version)
    else:
        maybe_ver = poc.live_version or versions.latest(poc)
        if maybe_ver is None:
            raise DomainError("poc_not_upgradable", "This PoC has no version to upgrade.", 409)
        target_ver = maybe_ver

    if _has_hard_check_failures(target_ver):
        raise DomainError("poc_not_upgradable", "Fix hard check failures before requesting an upgrade.", 409)

    now = timezone.now()
    month_start, month_end = _month_bounds(now)

    with transaction.atomic():
        locked_poc = (
            PocSite.objects.select_for_update(no_key=True, of=("self",)).select_related("startup").get(pk=poc.pk)
        )
        if locked_poc.status in NON_UPGRADABLE_POC_STATUSES:
            raise DomainError("poc_not_upgradable", "This PoC cannot be upgraded in its current state.", 409)

        if PocUpgrade.objects.filter(poc__startup=locked_poc.startup, status__in=ACTIVE_UPGRADE_STATUSES).exists():
            raise DomainError("upgrade_already_active", "This startup already has an active upgrade.", 409)

        monthly_count = (
            PocUpgrade.objects.filter(requested_by=user, created_at__gte=month_start, created_at__lt=month_end)
            .exclude(status=UpgradeStatus.REJECTED)
            .count()
        )
        if monthly_count >= MAX_UPGRADES_PER_USER_MONTH:
            raise DomainError(
                "upgrade_quota_exceeded",
                f"You can request at most {MAX_UPGRADES_PER_USER_MONTH} upgrades per calendar month.",
                429,
                {
                    "limit": MAX_UPGRADES_PER_USER_MONTH,
                    "used": monthly_count,
                    "resets_at": month_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "retry_after": max(1, int((month_end - now).total_seconds())),
                },
            )

        charging = bool(platform_settings.get("CHARGING_ENABLED"))
        spender = quotas._credit_spender
        credit_ref = ""
        if charging and spender is not None:
            res = spender(user, kind="poc_upgrade", ref=locked_poc.id)
            credit_ref = str(res) if res is not None else f"credit:{locked_poc.id}"
            gate = UpgradeGate.CREDIT
            status = UpgradeStatus.APPROVED
        else:
            gate = UpgradeGate.ADMIN_APPROVAL
            status = UpgradeStatus.REQUESTED

        upgrade = PocUpgrade.objects.create(
            poc=locked_poc,
            requested_by=user,
            base_version=target_ver.version,
            gate=gate,
            status=status,
            credit_ref=credit_ref,
        )
        audit.record(
            actor=user,
            action="poc.upgrade_requested",
            target_type="poc_upgrade",
            target_id=upgrade.pk,
            data={"poc_id": locked_poc.poc_id, "gate": gate, "base_version": target_ver.version},
        )
        events.emit(
            "poc.upgrade_requested",
            {"upgrade_id": str(upgrade.pk), "poc_id": locked_poc.poc_id, "gate": gate},
        )
        if status == UpgradeStatus.APPROVED:
            _enqueue_build_job(upgrade, user)

    return {"id": str(upgrade.pk), "status": upgrade.status, "gate": upgrade.gate}


def serialize_upgrade(poc: PocSite, upgrade: PocUpgrade | None) -> dict[str, Any]:
    if upgrade is None:
        return {"upgrade": None}
    custom_url: str | None = f"{poc.public_url}/custom/" if upgrade.status in RUNNING_UPGRADE_STATUSES else None
    return {
        "id": str(upgrade.pk),
        "status": upgrade.status,
        "gate": upgrade.gate,
        "base_version": upgrade.base_version,
        "expires_at": upgrade.expires_at.isoformat() if upgrade.expires_at else None,
        "renewed": upgrade.renewed,
        "decision_reason": upgrade.decision_reason,
        "failure": upgrade.failure,
        "custom_url": custom_url,
    }


def get_upgrade(poc: PocSite, user: User) -> dict[str, Any]:
    require_flag()
    latest = PocUpgrade.objects.filter(poc=poc).order_by("-created_at", "-id").first()
    return serialize_upgrade(poc, latest)


def renew_upgrade(poc: PocSite, user: User) -> dict[str, Any]:
    require_flag()
    with transaction.atomic():
        upgrade = (
            PocUpgrade.objects.select_for_update()
            .filter(poc=poc, status__in=RUNNING_UPGRADE_STATUSES)
            .order_by("-created_at")
            .first()
        )
        if upgrade is None:
            raise DomainError("not_found", "No running upgrade found for this PoC.", 404)
        if upgrade.renewed:
            raise DomainError("already_renewed", "This upgrade has already been renewed once.", 409)
        base_exp = upgrade.expires_at or timezone.now()
        new_exp = base_exp + timedelta(days=UPGRADE_LIFETIME_DAYS)
        upgrade.expires_at = new_exp
        upgrade.renewed = True
        upgrade.save(update_fields=["expires_at", "renewed", "updated_at"])
        audit.record(
            actor=user,
            action="poc.upgrade_renewed",
            target_type="poc_upgrade",
            target_id=upgrade.pk,
            data={"poc_id": poc.poc_id, "expires_at": new_exp.isoformat()},
        )
        upstream = upgrade.upstream_url

        def _update_cfg() -> None:
            if upstream:
                _write_upgrade_config(poc.poc_id, upstream, new_exp)
                _safe_runtime_refresh(poc.poc_id)

        transaction.on_commit(_update_cfg)

    return serialize_upgrade(poc, upgrade)


def cancel_upgrade(poc: PocSite, user: User) -> dict[str, str]:
    require_flag()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True, of=("self",)).get(pk=poc.pk)
        upgrade = (
            PocUpgrade.objects.select_for_update()
            .filter(poc=locked_poc, status__in=ACTIVE_UPGRADE_STATUSES)
            .order_by("-created_at")
            .first()
        )
        if upgrade is None:
            raise DomainError("not_found", "No active upgrade found for this PoC.", 404)
        container_ref = upgrade.container_ref
        upgrade.status = UpgradeStatus.EXPIRED
        upgrade.decision_reason = "cancelled"
        upgrade.save(update_fields=["status", "decision_reason", "updated_at"])
        locked_poc.tier = PocTier.DEFAULT
        locked_poc.save(update_fields=["tier", "updated_at"])
        audit.record(
            actor=user,
            action="poc.upgrade_cancelled",
            target_type="poc_upgrade",
            target_id=upgrade.pk,
            data={"poc_id": locked_poc.poc_id},
        )
        poc_id_str = locked_poc.poc_id

        def _cleanup() -> None:
            _safe_destroy_container(container_ref)
            _delete_upgrade_config(poc_id_str)
            _safe_runtime_refresh(poc_id_str)

        transaction.on_commit(_cleanup)

    return {"status": UpgradeStatus.EXPIRED}


def list_upgrade_requests(status: str = UpgradeStatus.REQUESTED) -> QuerySet[PocUpgrade]:
    """ADMN-F12 interface: list upgrade requests oldest first."""
    qs = PocUpgrade.objects.select_related("poc", "poc__startup", "requested_by").order_by("created_at", "id")
    if status:
        qs = qs.filter(status=status)
    return qs


def decide_upgrade(upgrade: PocUpgrade, decision: str, actor: User, reason: str) -> PocUpgrade:
    """ADMN-F12 interface: approve or reject a requested upgrade (Admin only, flag re-checked)."""
    require_flag()
    if getattr(actor, "role", None) != Role.ADMIN:
        raise DomainError("forbidden_role", "Only administrators can decide upgrade requests.", 403)
    if decision not in ("approve", "reject"):
        raise DomainError("validation_error", "Decision must be 'approve' or 'reject'.", 400)
    cleaned_reason = reason.strip() if isinstance(reason, str) else ""
    if not cleaned_reason or len(cleaned_reason) > 500:
        raise DomainError("validation_error", "Reason must be 1 to 500 characters.", 400)

    with transaction.atomic():
        locked = (
            PocUpgrade.objects.select_for_update(no_key=True)
            .select_related("poc", "poc__startup", "requested_by")
            .get(pk=upgrade.pk)
        )
        before_status = locked.status
        if before_status != UpgradeStatus.REQUESTED:
            raise DomainError("illegal_transition", f"Cannot decide an upgrade in status '{before_status}'.", 409)

        new_status = UpgradeStatus.APPROVED if decision == "approve" else UpgradeStatus.REJECTED
        locked.status = new_status
        locked.decided_by = actor
        locked.decision_reason = cleaned_reason
        locked.save(update_fields=["status", "decided_by", "decision_reason", "updated_at"])

        audit.record(
            actor=actor,
            action=f"poc.upgrade_{decision}d",
            target_type="poc_upgrade",
            target_id=locked.pk,
            data={
                "poc_id": locked.poc.poc_id,
                "before": before_status,
                "after": new_status,
                "reason": cleaned_reason,
            },
        )
        event_name = "poc.upgrade_approved" if decision == "approve" else "poc.upgrade_rejected"
        events.emit(event_name, {"upgrade_id": str(locked.pk), "poc_id": locked.poc.poc_id})
        body_text = (
            "Your PoC upgrade request was approved and is now building."
            if decision == "approve"
            else f"Your PoC upgrade request was declined: {cleaned_reason}"
        )
        notifications.notify(
            locked.poc.startup.owner_id,
            event_name,
            body=body_text,
            path=f"/startups/{locked.poc.startup_id}/poc",
            dedupe_key=f"poc-upgrade-{decision}:{locked.pk}",
        )
        if decision == "approve":
            _enqueue_build_job(locked, locked.requested_by)

    return locked


def _mark_failed(upgrade: PocUpgrade, code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    failure: dict[str, Any] = {"code": code, "message": message}
    if details:
        failure["details"] = details
    upgrade.status = UpgradeStatus.FAILED
    upgrade.failure = failure
    upgrade.save(update_fields=["status", "failure", "updated_at"])
    return {"upgrade_id": str(upgrade.pk), "status": UpgradeStatus.FAILED, "failure": failure}


def run_build_job(upgrade_id: str, job: Job | None = None) -> dict[str, Any]:
    """Execute the `poc.upgrade_build` job: codegen -> static+bandit scan -> build -> run -> publish upgrade.json."""
    upgrade = PocUpgrade.objects.select_related("poc", "poc__startup", "requested_by").get(pk=upgrade_id)
    if not is_flag_enabled():
        return _mark_failed(upgrade, "feature_disabled", "Upgrade tier is disabled.")
    if upgrade.status != UpgradeStatus.APPROVED:
        return {"upgrade_id": str(upgrade.pk), "status": upgrade.status}

    poc = upgrade.poc
    requester = upgrade.requested_by
    base_ver = versions.get(poc, upgrade.base_version)
    spec_json = json.dumps(base_ver.spec, separators=(",", ":"), ensure_ascii=False)

    if job is not None:
        job_services.progress(job, 15)

    try:
        ai_res = ai.structured(
            UPGRADE_CODEGEN_TASK,
            UPGRADE_CODEGEN_PROMPT_ID,
            UPGRADE_CODEGEN_PROMPT_VERSION,
            UPGRADE_CODEGEN_SCHEMA_ID,
            user=requester,
            input={"poc_id": poc.poc_id, "template_key": poc.template},
            data_blocks=[{"source": "poc_spec", "content": spec_json}],
        )
    except AiPaused as exc:
        return _mark_failed(upgrade, "ai_paused", str(exc) or "AI is paused.")
    except (ProviderError, ProviderUnavailable, DomainError) as exc:
        code = exc.code if isinstance(exc, DomainError) else "ai_unavailable"
        return _mark_failed(upgrade, code, str(exc))

    output = ai_res.output if isinstance(ai_res.output, dict) else {}
    raw_files = output.get("files") or []
    default_cmd = ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]  # nosec B104 # noqa: S104 - container cmd
    start_command = output.get("start_command") or default_cmd
    if not isinstance(start_command, list) or not all(isinstance(s, str) for s in start_command):
        return _mark_failed(upgrade, "scan_failed", "Invalid start_command.")

    if job is not None:
        job_services.progress(job, 45)

    try:
        file_map, findings = scan_bundle(raw_files)
    except ScannerUnavailableError as exc:
        return _mark_failed(upgrade, "scanner_unavailable", str(exc))

    if findings:
        return _mark_failed(upgrade, "scan_failed", "Generated code failed security scan.", {"findings": findings})

    upgrade.status = UpgradeStatus.BUILDING
    upgrade.files_sha256 = _compute_bundle_sha256(file_map)
    upgrade.save(update_fields=["status", "files_sha256", "updated_at"])

    if job is not None:
        job_services.progress(job, 70)

    provider = containers.get_provider()
    container_ref = ""
    try:
        build_res = provider.build(str(upgrade.pk), file_map, start_command)
        run_res = provider.run(build_res.image_ref, cpu=0.5, memory_mb=512, env={}, network="none")
        container_ref = run_res.container_ref
    except Exception as exc:
        if container_ref:
            _safe_destroy_container(container_ref)
        return _mark_failed(upgrade, "provider_error", str(exc))

    now = timezone.now()
    expires_at = now + timedelta(days=UPGRADE_LIFETIME_DAYS)

    with transaction.atomic():
        upgrade.image_ref = build_res.image_ref
        upgrade.container_ref = container_ref
        upgrade.upstream_url = run_res.upstream_url
        upgrade.expires_at = expires_at
        upgrade.last_active_at = now
        upgrade.status = UpgradeStatus.RUNNING
        upgrade.failure = None
        upgrade.save(
            update_fields=[
                "image_ref",
                "container_ref",
                "upstream_url",
                "expires_at",
                "last_active_at",
                "status",
                "failure",
                "updated_at",
            ]
        )
        PocSite.objects.filter(pk=poc.pk).update(tier=PocTier.UPGRADE, updated_at=now)
        events.emit("poc.upgrade_started", {"upgrade_id": str(upgrade.pk), "poc_id": poc.poc_id})
        notifications.notify(
            poc.startup.owner_id,
            "poc.upgrade_started",
            body="Your upgraded PoC demo is now running.",
            path=f"/startups/{poc.startup_id}/poc",
            dedupe_key=f"poc-upgrade-started:{upgrade.pk}",
        )

    _write_upgrade_config(poc.poc_id, run_res.upstream_url, expires_at)
    _safe_runtime_refresh(poc.poc_id)
    if job is not None:
        job_services.progress(job, 100)
    return {"upgrade_id": str(upgrade.pk), "status": UpgradeStatus.RUNNING, "upstream_url": run_res.upstream_url}


def scale_idle_upgrades(*, now: datetime | None = None) -> int:
    """Beat task (every 10 min): scale idle running containers to zero, and detect woken containers."""
    if not is_flag_enabled():
        return 0
    current = now or timezone.now()
    idle_cutoff = current - timedelta(minutes=IDLE_SCALE_MINUTES)
    provider = containers.get_provider()
    changed = 0

    for upgrade in PocUpgrade.objects.filter(status__in=RUNNING_UPGRADE_STATUSES):
        if not upgrade.container_ref:
            continue
        st = provider.status(upgrade.container_ref)
        last_req = st.last_request_at or upgrade.last_active_at or upgrade.created_at
        if upgrade.status == UpgradeStatus.RUNNING and last_req <= idle_cutoff:
            provider.scale_to_zero(upgrade.container_ref)
            upgrade.status = UpgradeStatus.SCALED_TO_ZERO
            upgrade.save(update_fields=["status", "updated_at"])
            changed += 1
        elif upgrade.status == UpgradeStatus.SCALED_TO_ZERO and st.state == "running":
            upgrade.status = UpgradeStatus.RUNNING
            upgrade.last_active_at = st.last_request_at or current
            upgrade.save(update_fields=["status", "last_active_at", "updated_at"])
            changed += 1
    return changed


def expire_upgrades(*, now: datetime | None = None) -> int:
    """Hourly beat task: expire upgrades past `expires_at` or belonging to taken_down/expired PoCs."""
    if not is_flag_enabled():
        return 0
    current = now or timezone.now()
    candidates = PocUpgrade.objects.select_related("poc", "poc__startup").filter(status__in=RUNNING_UPGRADE_STATUSES)
    expired_count = 0

    for upgrade in candidates:
        poc = upgrade.poc
        should_expire = (upgrade.expires_at is not None and upgrade.expires_at <= current) or poc.status in (
            PocSiteStatus.TAKEN_DOWN,
            PocSiteStatus.EXPIRED,
        )
        if not should_expire:
            continue
        container_ref = upgrade.container_ref
        with transaction.atomic():
            upgrade.status = UpgradeStatus.EXPIRED
            upgrade.save(update_fields=["status", "updated_at"])
            PocSite.objects.filter(pk=poc.pk).update(tier=PocTier.DEFAULT, updated_at=current)
            events.emit("poc.upgrade_expired", {"upgrade_id": str(upgrade.pk), "poc_id": poc.poc_id})
            notifications.notify(
                poc.startup.owner_id,
                "poc.upgrade_expired",
                body="Your PoC upgrade has expired and returned to the standard demo tier.",
                path=f"/startups/{poc.startup_id}/poc",
                dedupe_key=f"poc-upgrade-expired:{upgrade.pk}",
            )
        _safe_destroy_container(container_ref)
        _delete_upgrade_config(poc.poc_id)
        _safe_runtime_refresh(poc.poc_id)
        expired_count += 1
    return expired_count


def stop_all(poc: PocSite, reason: str) -> int:
    """Stop and expire all active upgrades for `poc` (called by `publishing.takedown`)."""
    active = list(PocUpgrade.objects.filter(poc=poc, status__in=ACTIVE_UPGRADE_STATUSES))
    if not active:
        return 0
    refs = [u.container_ref for u in active if u.container_ref]
    PocUpgrade.objects.filter(pk__in=[u.pk for u in active]).update(
        status=UpgradeStatus.EXPIRED,
        decision_reason=reason[:500],
        updated_at=timezone.now(),
    )
    PocSite.objects.filter(pk=poc.pk).update(tier=PocTier.DEFAULT, updated_at=timezone.now())

    def _cleanup() -> None:
        for ref in refs:
            _safe_destroy_container(ref)
        _delete_upgrade_config(poc.poc_id)
        _safe_runtime_refresh(poc.poc_id)

    transaction.on_commit(_cleanup)
    return len(active)
