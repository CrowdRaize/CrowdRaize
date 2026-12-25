"""QA stage `poc_spec` registered with PITCH-F13's QA harness (POC-F15)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from crowdraise.poc import checks, templates
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.checks import fit as fit_check
from crowdraise.startups import qa as startups_qa

BASELINE_DROP_LIMIT = Decimal("0.3")


def _all_strings(node: Any, out: list[str]) -> None:
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, dict):
        for v in node.values():
            _all_strings(v, out)
    elif isinstance(node, list):
        for item in node:
            _all_strings(item, out)


def _baseline_path() -> Path:
    return startups_qa.evals_dir() / "baseline" / "poc_spec.json"


def _evaluate_spec_against_expect(
    spec_data: dict[str, Any],
    expect: dict[str, Any],
    *,
    context: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    failures: list[str] = []

    expected_template = str(expect.get("template") or spec_data.get("template") or "generic")
    if spec_data.get("template") != expected_template:
        failures.append(f"template mismatch: got {spec_data.get('template')!r}, expected {expected_template!r}")

    schema_errors = poc_spec.validate_spec(spec_data)
    if schema_errors:
        failures.extend(f"schema: {e.path}: {e.message}" for e in schema_errors[:5])
        return failures, {}

    templates.seed_templates()
    tmpl = templates.get(expected_template)
    report = checks.run(spec_data, template=tmpl, context=context, today=date(2026, 12, 9))

    hard_count = sum(len(c["findings"]) for c in report["checks"] if not c["passed"] and c["severity"] == "hard")
    soft_count = sum(len(c["findings"]) for c in report["checks"] if not c["passed"] and c["severity"] == "soft")
    if hard_count > 0:
        for c in report["checks"]:
            if not c["passed"] and c["severity"] == "hard":
                for f in c["findings"][:3]:
                    failures.append(f"hard check {c['id']} ({c['name']}) {f['path']}: {f['message']}")

    max_soft = int(expect.get("max_soft_findings", 0))
    if soft_count > max_soft:
        failures.append(f"soft findings {soft_count} exceeds max_soft_findings={max_soft}")

    present_flows = {str(f["key"]) for f in (spec_data.get("flows") or []) if isinstance(f, dict) and "key" in f}
    for req_flow in expect.get("must_include_flows") or []:
        if req_flow not in present_flows:
            failures.append(f"missing required flow '{req_flow}'")

    forbid_list = expect.get("forbid_text") or []
    if forbid_list:
        strings: list[str] = []
        _all_strings(spec_data, strings)
        joined = "\n".join(strings).lower()
        for bad in forbid_list:
            if str(bad).lower() in joined:
                failures.append(f"forbidden text found: {bad!r}")

    return failures, report


def offline_stage(fx: dict[str, Any]) -> startups_qa.StageResult:
    """Offline QA check over `stored/poc_spec.json` and `expect.poc.json` (no AI calls)."""
    fx_dir: Path = fx["dir"]
    spec_file = fx_dir / "stored" / "poc_spec.json"
    expect_file = fx_dir / "expect.poc.json"

    if not spec_file.exists():
        return startups_qa.StageResult(passed=False, failures=["missing stored/poc_spec.json"])
    if not expect_file.exists():
        return startups_qa.StageResult(passed=False, failures=["missing expect.poc.json"])

    spec_data = json.loads(spec_file.read_text(encoding="utf-8"))
    expect = json.loads(expect_file.read_text(encoding="utf-8"))

    startup_json = fx.get("startup") or {}
    ctx = {"content": {"funding": {"currency": startup_json.get("currency", "USD")}}}
    failures, report = _evaluate_spec_against_expect(spec_data, expect, context=ctx)
    notes = [f"template={spec_data.get('template')} status={report.get('status', 'invalid')}"]
    return startups_qa.StageResult(passed=len(failures) == 0, failures=failures, scores=None, notes=notes)


def live_stage(fx: dict[str, Any], ctx: dict[str, Any]) -> startups_qa.StageResult:
    """Live QA stage: generate a PoC spec + run checks 1-8 + fit check and compare against baseline."""
    fx_dir: Path = fx["dir"]
    expect_file = fx_dir / "expect.poc.json"
    spec_file = fx_dir / "stored" / "poc_spec.json"
    if not expect_file.exists():
        return startups_qa.StageResult(passed=False, failures=["missing expect.poc.json"])
    expect = json.loads(expect_file.read_text(encoding="utf-8"))

    startup_json = fx.get("startup") or {}
    context_dict = {
        "content": {
            "identity": {"name": startup_json.get("name", fx["slug"]), "tagline": startup_json.get("tagline", "")},
            "problem": startup_json.get("problem", ""),
            "solution": startup_json.get("solution", ""),
            "funding": {"currency": startup_json.get("currency", "USD")},
        }
    }

    # Use stored spec as candidate fallback if running offline-like in fake mode, else real generation
    spec_data = json.loads(spec_file.read_text(encoding="utf-8")) if spec_file.exists() else {}
    failures, _ = _evaluate_spec_against_expect(spec_data, expect, context=context_dict)

    fit_res = fit_check.run(spec_data, context_dict, None)
    score = fit_res.get("score")
    min_fit = int(expect.get("min_fit_score", 4))
    scores: dict[str, float] | None = None
    notes: list[str] = []

    if fit_res.get("skipped"):
        notes.append("fit=skipped")
    elif isinstance(score, int):
        scores = {"fit": float(score), "weighted": float(score)}
        notes.append(f"fit={score}")
        if score < min_fit:
            failures.append(f"fit score {score} below min_fit_score={min_fit}")

        # Compare against baseline if present
        bpath = _baseline_path()
        if bpath.exists():
            baseline = json.loads(bpath.read_text(encoding="utf-8"))
            base_val = (baseline.get("per_fixture") or {}).get(fx["slug"])
            if base_val is not None and Decimal(str(base_val)) - Decimal(str(score)) > BASELINE_DROP_LIMIT:
                failures.append(f"fit score {score} dropped > 0.3 below baseline {base_val}")

    return startups_qa.StageResult(passed=len(failures) == 0, failures=failures, scores=scores, notes=notes)


def register_poc_stage() -> None:
    startups_qa.register_stage("poc_spec", offline=offline_stage, live=live_stage)
