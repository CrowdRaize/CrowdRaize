"""PoC spec checker orchestrator, hooks for F04/F05/F10, and API helpers (POC-F15)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import redis
import structlog
from django.conf import settings
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.platform.errors import DomainError
from crowdraise.poc import generation, publishing, templates, versions
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.checks import code_checks, fit
from crowdraise.poc.models import PocSite, PocSpecVersion, PocTemplate
from crowdraise.startups import services as startups

logger = structlog.get_logger(__name__)

CHECKER_VERSION = "v1"
FIT_CHECK_DAILY_LIMIT = 5


def _safe_run(
    check_id: int,
    name: str,
    severity: str,
    fn: Callable[[], list[dict[str, str]]],
) -> dict[str, Any]:
    try:
        findings = fn()[: code_checks.MAX_FINDINGS_PER_CHECK]
        return {
            "id": check_id,
            "name": name,
            "severity": severity,
            "passed": len(findings) == 0,
            "findings": findings,
        }
    except Exception:
        logger.exception("poc.check_crashed", check_id=check_id, check_name=name)
        return {
            "id": check_id,
            "name": name,
            "severity": "hard",
            "passed": False,
            "findings": [{"path": "", "message": "check crashed"}],
        }


def run(
    spec: dict[str, Any],
    *,
    template: PocTemplate,
    context: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Run deterministic code checks 1–8 on `spec` and return a structured `CheckReport` dict."""
    checks_out: list[dict[str, Any]] = []

    checks_out.append(_safe_run(1, "Reachability", "hard", lambda: code_checks.check_reachability(spec)))
    checks_out.append(_safe_run(2, "Data bindings", "hard", lambda: code_checks.check_data_bindings(spec)))
    checks_out.append(_safe_run(3, "Records valid", "hard", lambda: code_checks.check_records_valid(spec)))
    checks_out.append(
        _safe_run(
            4,
            "No placeholder data",
            "soft",
            lambda: code_checks.check_no_placeholder_data(spec, context=context, today=today),
        )
    )

    flow_outcomes: dict[str, dict[str, Any]] = {}

    def _run_flows() -> list[dict[str, str]]:
        nonlocal flow_outcomes
        f_findings, flow_outcomes = code_checks.check_flows_run(spec, today=today)
        return f_findings

    checks_out.append(_safe_run(5, "Flows run", "hard", _run_flows))
    checks_out.append(
        _safe_run(
            6,
            "Template conformance",
            "hard",
            lambda: code_checks.check_template_conformance(spec, template, flow_outcomes),
        )
    )
    checks_out.append(_safe_run(7, "Forms and logins", "hard", lambda: code_checks.check_forms_and_logins(spec)))
    checks_out.append(_safe_run(8, "Contrast", "soft", lambda: code_checks.check_contrast(spec)))

    has_hard = any(not c["passed"] and c["severity"] == "hard" for c in checks_out)
    has_soft = any(not c["passed"] and c["severity"] == "soft" for c in checks_out)
    status = "hard_fail" if has_hard else ("soft_fail" if has_soft else "pass")

    return {
        "checker_version": CHECKER_VERSION,
        "status": status,
        "checks": checks_out,
        "fit": None,
        "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def build_fix_before_publishing(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten failed checks into a prioritized list (hard findings first)."""
    hard_items: list[dict[str, Any]] = []
    soft_items: list[dict[str, Any]] = []
    for chk in report.get("checks") or []:
        if chk.get("passed"):
            continue
        sev = str(chk.get("severity") or "soft")
        bucket = hard_items if sev == "hard" else soft_items
        for finding in chk.get("findings") or []:
            bucket.append(
                {
                    "check_id": chk.get("id"),
                    "name": chk.get("name"),
                    "severity": sev,
                    "path": finding.get("path", ""),
                    "message": finding.get("message", ""),
                }
            )
    return hard_items + soft_items


def format_check_response(version_num: int, report: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": version_num,
        "status": report.get("status", "pass"),
        "fix_before_publishing": build_fix_before_publishing(report),
        "report": report,
    }


def _context_dict_for_poc(poc: PocSite) -> dict[str, Any] | None:
    ctx_row = startups.get_context(poc.startup_id)
    if ctx_row is None:
        return None
    return {"content": ctx_row.content}


def generation_checker(spec_data: dict[str, Any], template: PocTemplate, ctx_row: Any) -> generation.CheckOutcome:
    """POC-F04 generation hook: hard findings become retry errors; soft findings stay in report."""
    ctx_dict = {"content": ctx_row.content} if ctx_row is not None and hasattr(ctx_row, "content") else None
    report = run(spec_data, template=template, context=ctx_dict)
    hard_errors: list[poc_spec.SpecError] = []
    for chk in report["checks"]:
        if not chk["passed"] and chk["severity"] == "hard":
            for f in chk["findings"]:
                hard_errors.append(
                    poc_spec.SpecError(
                        code=f"check_{chk['id']}",
                        path=str(f.get("path", "")),
                        message=str(f.get("message", "")),
                    )
                )
    return generation.CheckOutcome(hard_errors=hard_errors, report=report)


def generation_fit_checker(
    spec_data: dict[str, Any],
    ctx_row: Any,
    user: User | None,
    report: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """POC-F04 post-code-check fit hook: attaches Check 9 fit result."""
    if report is None:
        return None
    ctx_dict = {"content": ctx_row.content} if ctx_row is not None and hasattr(ctx_row, "content") else None
    fit_res = fit.run(spec_data, ctx_dict, user)
    return fit.apply_fit_to_report(report, fit_res)


def version_checker(spec_data: dict[str, Any], poc: PocSite) -> dict[str, Any] | None:
    """POC-F05 version creation hook: runs checks 1–8 (never blocks creation)."""
    tmpl = templates.get(poc.template)
    return run(spec_data, template=tmpl, context=_context_dict_for_poc(poc))


def publish_gate(poc: PocSite, version: PocSpecVersion, acknowledged: bool) -> None:
    """POC-F10 publish gate: blocks hard failures (409) and unacknowledged soft failures (409)."""
    report = version.check_report
    if report is None:
        tmpl = templates.get(poc.template)
        report = run(version.spec, template=tmpl, context=_context_dict_for_poc(poc))
        versions.set_check_report(version, report)

    items = build_fix_before_publishing(report)
    hard = [i for i in items if i["severity"] == "hard"]
    soft = [i for i in items if i["severity"] == "soft"]

    if hard:
        raise DomainError(
            "poc_check_failed",
            "Fix hard check failures before publishing this PoC.",
            409,
            {"hard": hard},
        )
    if soft and not acknowledged:
        raise DomainError(
            "soft_failures_unacknowledged",
            "Acknowledge soft check warnings before publishing this PoC.",
            409,
            {"soft": soft},
        )
    if soft and acknowledged:
        check_ids = sorted({int(i["check_id"]) for i in soft if i.get("check_id") is not None})
        audit.record(
            actor=None,
            action="poc.soft_failures_acknowledged",
            target_type="poc_site",
            target_id=poc.pk,
            data={"poc_id": poc.poc_id, "version": version.version, "check_ids": check_ids},
        )


def _enforce_fit_throttle(poc: PocSite) -> None:
    day = timezone.now().astimezone(UTC).strftime("%Y-%m-%d")
    key = f"poc:fit_rl:{poc.poc_id}:{day}"
    try:
        rclient = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
        count = int(rclient.incr(key))
        if count == 1:
            rclient.expire(key, 86400)
        if count > FIT_CHECK_DAILY_LIMIT:
            raise DomainError(
                "rate_limited",
                f"Fit check can be run at most {FIT_CHECK_DAILY_LIMIT} times per PoC per day.",
                429,
                {"retry_after": 3600},
            )
    except DomainError:
        raise
    except Exception:
        logger.warning("poc.fit_throttle_redis_error", poc_id=poc.poc_id)


def get_check(poc: PocSite, *, version_num: int | None = None) -> dict[str, Any]:
    ver = versions.get(poc, version_num) if version_num is not None else versions.latest(poc)
    if ver is None:
        raise DomainError("not_found", "Not found.", 404)
    report = ver.check_report
    if report is None:
        tmpl = templates.get(poc.template)
        report = run(ver.spec, template=tmpl, context=_context_dict_for_poc(poc))
        versions.set_check_report(ver, report)
    return format_check_response(ver.version, report)


def recompute_check(
    poc: PocSite,
    user: User,
    *,
    version_num: int | None = None,
    include_fit: bool = False,
) -> dict[str, Any]:
    ver = versions.get(poc, version_num) if version_num is not None else versions.latest(poc)
    if ver is None:
        raise DomainError("not_found", "Not found.", 404)
    if include_fit:
        _enforce_fit_throttle(poc)
    tmpl = templates.get(poc.template)
    ctx_dict = _context_dict_for_poc(poc)
    report = run(ver.spec, template=tmpl, context=ctx_dict)
    if include_fit:
        fit_res = fit.run(ver.spec, ctx_dict, user)
        report = fit.apply_fit_to_report(report, fit_res)
    versions.set_check_report(ver, report)
    return format_check_response(ver.version, report)


def register_hooks() -> None:
    generation.register_checker(generation_checker)
    generation.register_fit_checker(generation_fit_checker)
    versions.register_checker(version_checker)
    publishing.register_gate(publish_gate)
