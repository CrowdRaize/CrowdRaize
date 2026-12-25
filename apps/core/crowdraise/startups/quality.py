# ruff: noqa: E501
"""Document quality gate (PITCH-F12): code checks, the AI rubric, one regeneration and flagging."""

import json
import re
from decimal import Decimal
from typing import Any

from crowdraise.platform import ai, ai_budget
from crowdraise.platform.errors import DomainError
from crowdraise.startups.artifacts import GenContext, KindSpec
from crowdraise.startups.artifacts.generation import ARTIFACT_TOKEN_BUDGET

WEIGHTS = {
    "grounding": Decimal(30),
    "specificity": Decimal(20),
    "consistency": Decimal(15),
    "completeness": Decimal(15),
    "investor_usefulness": Decimal(10),
    "clarity": Decimal(10),
}
DEFAULTS = {"pass_weighted": 3.5, "min_dimension": 3, "min_grounding": 4}
PLACEHOLDER = re.compile(r"\b(lorem ipsum|tbd|todo|xxx+|insert here|placeholder)\b|\[[A-Za-z ]{2,30}\]", re.IGNORECASE)
FLAGGED_PUBLISH_MODE = "confirm"


def thresholds() -> dict[str, float]:
    from crowdraise.platform import settings as platform_settings

    try:
        configured = platform_settings.get("quality_thresholds")
    except Exception:
        configured = None
    return {**DEFAULTS, **(configured if isinstance(configured, dict) else {})}


def _strings(node: Any):  # type: ignore[no-untyped-def]
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def code_checks(kind: str, content: dict[str, Any], context: Any, feasibility: Any = None) -> list[dict[str, str]]:
    from crowdraise.startups.artifacts.feasibility import facts_of

    issues: list[dict[str, str]] = []

    def bad(code: str, path: str = "$") -> None:
        issues.append({"code": code, "path": path})

    if content.get("facts") != facts_of(context):
        bad("facts_mismatch", "facts")
    if any(PLACEHOLDER.search(s) for s in _strings({k: v for k, v in content.items() if k != "facts"})):
        bad("placeholder_text")
    if kind == "feasibility":
        funds = content.get("financials", {}).get("use_of_funds", [])
        if funds and sum(Decimal(str(u["pct"])) for u in funds) != Decimal(100):
            bad("funds_not_100", "financials.use_of_funds")
        if sum(1 for g in content.get("assumptions_and_gaps", []) if g.get("kind") == "assumption") < 3:
            bad("too_few_assumptions", "assumptions_and_gaps")
        if "computed" not in content:
            bad("score_missing", "computed")
    elif kind == "deck":
        if not 10 <= len(content.get("slides", [])) <= 13:
            bad("slide_count", "slides")
    if kind in ("proposal", "summary") and feasibility is not None:
        feas = feasibility.content
        if kind == "summary":
            sh = content.get("shared", {})
            if sh.get("score") != feas["computed"]["score"] or sh.get("verdict") != feas["computed"]["verdict"]:
                bad("score_mismatch", "shared")
            pages = (content.get("render_info") or {}).get("pages")
            if pages is not None and pages > 1:
                bad("summary_pages", "render_info")
        else:
            if content.get("shared", {}).get("projection") != feas["financials"]["projection"]:
                bad("projection_mismatch", "shared.projection")
    return issues


def weighted(scores: dict[str, int]) -> Decimal:
    total = sum(WEIGHTS[k] * Decimal(int(scores[k])) for k in WEIGHTS) / Decimal(100)
    return total.quantize(Decimal("0.01"))


def passes(scores: dict[str, int]) -> bool:
    t = thresholds()
    return (
        weighted(scores) >= Decimal(str(t["pass_weighted"]))
        and min(scores[k] for k in WEIGHTS) >= t["min_dimension"]
        and scores["grounding"] >= t["min_grounding"]
    )


def rubric(spec: KindSpec, content: dict[str, Any], context: Any, ctx: GenContext) -> dict[str, Any]:
    result = ai.structured(
        "artifact_quality_check", "artifact_quality_check", "v1", "quality/check.v1",
        user=ctx.user, input={"kind": spec.kind},
        data_blocks=[
            {"source": "project_context", "content": json.dumps(context.content, sort_keys=True)},
            {"source": "document", "content": json.dumps(content, sort_keys=True)},
        ],
        token_budget=ARTIFACT_TOKEN_BUDGET,
    )  # fmt: skip
    out = result.output if isinstance(result.output, dict) else {}
    scores = out.get("scores")
    if not isinstance(scores, dict) or set(scores) != set(WEIGHTS):
        raise DomainError("quality_check_invalid", "The quality check answered badly.", 502)
    return {"scores": {k: int(v) for k, v in scores.items()}, "weak_sections": list(out.get("weak_sections", []))[:5]}


def evaluate(
    spec: KindSpec, content: dict[str, Any], context: Any, ctx: GenContext, *, attempts: int
) -> dict[str, Any]:
    """The `quality` value for one version of the content: status passed | flagged | unchecked."""
    issues = code_checks(spec.kind, content, context, ctx.feasibility)
    q: dict[str, Any] = {"status": "unchecked", "attempts": attempts, "code_issues": issues}
    if issues:  # a document that fails the code checks is not worth an AI call on this attempt
        q.update(status="flagged", reason="code_checks")
        return q
    if not ai_budget.policy().allows("reducible"):
        q["reason"] = "ai_degraded"
        return q
    try:
        r = rubric(spec, content, context, ctx)
    except DomainError as exc:
        q["reason"] = exc.code
        return q
    q.update(scores=r["scores"], weak_sections=r["weak_sections"], weighted=str(weighted(r["scores"])))
    q["status"] = "passed" if passes(r["scores"]) and not issues else "flagged"
    return q
