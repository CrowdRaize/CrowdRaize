"""Small-model product fit check (Check 9, soft, budget class reducible, POC-F15)."""

from __future__ import annotations

import json
from typing import Any

import structlog

from crowdraise.accounts.models import User
from crowdraise.platform import ai, ai_budget
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

FIT_TASK = "poc_fit_check"
FIT_PROMPT_ID = "poc_fit_check"
FIT_PROMPT_VERSION = "v1"
FIT_SCHEMA_ID = "ai/poc_fit_check.v1"


def _compact_spec_view(spec: dict[str, Any]) -> dict[str, Any]:
    raw_sd = spec.get("sample_data")
    sample_data: dict[str, Any] = raw_sd if isinstance(raw_sd, dict) else {}
    return {
        "template": spec.get("template"),
        "currency": spec.get("currency"),
        "branding": spec.get("branding"),
        "pages": [
            {"key": p.get("key"), "type": p.get("type"), "title": p.get("title")}
            for p in (spec.get("pages") or [])
            if isinstance(p, dict)
        ],
        "entities": [
            {
                "key": e.get("key"),
                "label": e.get("label"),
                "fields": [f.get("key") for f in (e.get("fields") or []) if isinstance(f, dict)],
                "sample_records": (sample_data.get(str(e.get("key") or "")) or [])[:5],
            }
            for e in (spec.get("entities") or [])
            if isinstance(e, dict)
        ],
        "flows": [
            {"key": f.get("key"), "label": f.get("label")} for f in (spec.get("flows") or []) if isinstance(f, dict)
        ],
    }


def _compact_startup_context(context: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(context, dict):
        return {}
    raw_content = context.get("content")
    content: dict[str, Any] = raw_content if isinstance(raw_content, dict) else context
    return {
        "identity": content.get("identity"),
        "problem": content.get("problem"),
        "solution": content.get("solution"),
    }


def run(spec: dict[str, Any], context: dict[str, Any] | None, user: User | None) -> dict[str, Any]:
    """Run check 9 (fit) with `poc_fit_check`, skipping gracefully when reducible AI is paused."""
    try:
        if not ai_budget.policy().allows("reducible"):
            return {"score": None, "notes": [], "mismatched_paths": [], "skipped": True, "reason": "budget"}
    except Exception:
        logger.warning("poc.fit_budget_check_failed", exc_info=True)

    startup_block = json.dumps(_compact_startup_context(context), separators=(",", ":"), ensure_ascii=False)
    spec_block = json.dumps(_compact_spec_view(spec), separators=(",", ":"), ensure_ascii=False)

    try:
        res = ai.structured(
            FIT_TASK,
            FIT_PROMPT_ID,
            FIT_PROMPT_VERSION,
            FIT_SCHEMA_ID,
            user=user,
            input={"template_key": str(spec.get("template") or "")},
            data_blocks=[
                {"source": "startup_context", "content": startup_block},
                {"source": "poc_spec_view", "content": spec_block},
            ],
        )
    except AiPaused:
        return {"score": None, "notes": [], "mismatched_paths": [], "skipped": True, "reason": "budget"}
    except DomainError as exc:
        if exc.code == "ai_paused":
            return {"score": None, "notes": [], "mismatched_paths": [], "skipped": True, "reason": "budget"}
        logger.warning("poc.fit_check_error", code=exc.code)
        return {"score": None, "notes": [], "mismatched_paths": [], "skipped": True, "reason": "error"}
    except (ProviderError, ProviderUnavailable):
        logger.warning("poc.fit_check_unavailable")
        return {"score": None, "notes": [], "mismatched_paths": [], "skipped": True, "reason": "unavailable"}

    out = res.output if isinstance(res.output, dict) else {}
    score = int(out.get("score", 3))
    notes = [str(n)[:160] for n in (out.get("notes") or [])][:3]
    mismatched = [str(p) for p in (out.get("mismatched_paths") or [])][:5]
    return {
        "score": score,
        "notes": notes,
        "mismatched_paths": mismatched,
        "skipped": False,
    }


def apply_fit_to_report(report: dict[str, Any], fit_result: dict[str, Any]) -> dict[str, Any]:
    """Attach `fit_result` to a code-check report and add Check 9 soft finding if score < 3."""
    updated = dict(report)
    checks_list = [c for c in (report.get("checks") or []) if c.get("id") != 9]
    skipped = bool(fit_result.get("skipped"))
    score = fit_result.get("score")
    notes = list(fit_result.get("notes") or [])
    mismatched = list(fit_result.get("mismatched_paths") or [])

    updated["fit"] = {
        "score": score,
        "notes": notes,
        "skipped": skipped,
    }
    if not skipped and isinstance(score, int) and score < 3:
        findings = [
            {"path": p, "message": notes[0] if notes else f"Low product fit score ({score}/5)."}
            for p in (mismatched or ["/branding/product_name"])
        ]
        checks_list.append(
            {
                "id": 9,
                "name": "Fit",
                "severity": "soft",
                "passed": False,
                "findings": findings[:20],
            }
        )
        if updated.get("status") == "pass":
            updated["status"] = "soft_fail"

    updated["checks"] = checks_list
    return updated
