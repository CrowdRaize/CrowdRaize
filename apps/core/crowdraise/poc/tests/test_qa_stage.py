# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F15 QA stage poc_spec offline & live tests (POC-T97..T98)."""

from __future__ import annotations

import json
from io import StringIO
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from crowdraise.platform import ai_client
from crowdraise.poc import qa as poc_qa
from crowdraise.startups import qa as startups_qa


@pytest.mark.django_db
def test_poc_t97_qa_stage_offline_passes_all_12_and_catches_mutations(seeded_templates: int) -> None:
    poc_qa.register_poc_stage()
    res = startups_qa.run("offline", stage="poc_spec")
    assert res["gate_passed"] is True
    assert len(res["startups"]) == 12

    # Mutate loaded fixture copy in memory for FDIC and missing flow
    fx_cp = startups_qa.load_fixture(startups_qa.evals_dir() / "regression" / "06-campuspay")
    spec_cp = json.loads((fx_cp["dir"] / "stored" / "poc_spec.json").read_text())
    spec_cp["branding"]["tagline"] = "FDIC insured"
    expect_cp = json.loads((fx_cp["dir"] / "expect.poc.json").read_text())
    fails_cp, _ = poc_qa._evaluate_spec_against_expect(spec_cp, expect_cp)
    assert any("FDIC" in f for f in fails_cp)

    fx_hl = startups_qa.load_fixture(startups_qa.evals_dir() / "regression" / "01-handyloop")
    spec_hl = json.loads((fx_hl["dir"] / "stored" / "poc_spec.json").read_text())
    spec_hl["flows"] = [f for f in spec_hl["flows"] if f["key"] != "view_listing"]
    expect_hl = json.loads((fx_hl["dir"] / "expect.poc.json").read_text())
    fails_hl, _ = poc_qa._evaluate_spec_against_expect(spec_hl, expect_hl)
    assert any("view_listing" in f for f in fails_hl)


@pytest.mark.django_db
def test_poc_t98_qa_stage_live_with_fake_llm_and_ci_baseline_guard(seeded_templates: int, monkeypatch) -> None:
    poc_qa.register_poc_stage()
    res = startups_qa.run("live", stage="poc_spec")
    assert res["gate_passed"] is True
    assert len(res["startups"]) == 12

    # Drop fit score to 2 -> fails min_fit_score and baseline drop
    with mock.patch.dict(
        ai_client.FAKE_STRUCTURED_DEFAULTS,
        {"poc_fit_check": lambda req: {"score": 2, "notes": ["Low"], "mismatched_paths": ["/branding"]}},
    ):
        res_bad = startups_qa.run("live", stage="poc_spec", only="handyloop")
    assert res_bad["gate_passed"] is False

    monkeypatch.setenv("CI", "1")
    with pytest.raises(CommandError):
        call_command("poc_qa_accept_baseline", reviewer="CI Bot", stdout=StringIO())
