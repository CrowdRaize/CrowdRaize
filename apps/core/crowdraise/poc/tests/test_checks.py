# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F15 spec checker unit tests (POC-T87..T90)."""

from __future__ import annotations

import copy
from datetime import date
from unittest import mock

import pytest

from crowdraise.poc import checks, templates
from crowdraise.poc.checks import contrast
from crowdraise.poc.tests.factories import good_spec
from poc_spec import engine


@pytest.mark.django_db
def test_poc_t87_each_check_1_to_8_detects_its_defect_and_clean_passes(seeded_templates: int) -> None:
    T = date(2026, 12, 9)
    tm = templates.get("marketplace")
    clean = good_spec("marketplace")
    rep_clean = checks.run(clean, template=tm, today=T)
    assert rep_clean["status"] == "pass" and all(c["passed"] for c in rep_clean["checks"])

    # 1. Reachability (hard)
    s1 = copy.deepcopy(clean)
    s1["pages"].append(
        {
            "key": "orphan",
            "title": "Orphan",
            "type": "hidden",
            "blocks": [{"type": "text", "text": "x"}],
            "nav": {"show": False, "order": 9},
        }
    )
    r1 = checks.run(s1, template=tm, today=T)
    assert (
        r1["status"] == "hard_fail"
        and not r1["checks"][0]["passed"]
        and r1["checks"][0]["findings"][0]["path"] == "/pages/5"
    )

    # 2. Data bindings (hard)
    s2 = copy.deepcopy(clean)
    s2["sample_data"]["listing"] = s2["sample_data"]["listing"][:3]
    for o in s2["sample_data"]["order"]:
        o["listing_ref"] = s2["sample_data"]["listing"][0]["id"]
    r2 = checks.run(s2, template=tm, today=T)
    assert (
        r2["status"] == "hard_fail"
        and not r2["checks"][1]["passed"]
        and r2["checks"][1]["findings"][0]["path"] == "/pages/1"
    )

    # 3. Records valid (hard)
    s3 = copy.deepcopy(clean)
    del s3["sample_data"]["listing"][0]["title"]
    s3["sample_data"]["order"][0]["listing_ref"] = "dangling-id"
    r3 = checks.run(s3, template=tm, today=T)
    assert r3["status"] == "hard_fail" and not r3["checks"][2]["passed"]

    # 4. Placeholder, old date, wrong currency (soft)
    s4 = copy.deepcopy(clean)
    s4["pages"][0]["title"] = "Sample 1"
    s4["sample_data"]["listing"][0]["available_date"] = "2032-01-01"
    s4["currency"] = "EUR"
    r4 = checks.run(s4, template=tm, context={"content": {"funding": {"currency": "USD"}}}, today=T)
    assert r4["status"] == "soft_fail" and not r4["checks"][3]["passed"] and len(r4["checks"][3]["findings"]) >= 3

    # 5. Flow fails when create_record omits required field (hard)
    s5 = copy.deepcopy(clean)
    fl = next(f for f in s5["flows"] if f["key"] == "create_listing")
    del fl["steps"][0]["values"]["title"]
    r5 = checks.run(s5, template=tm, today=T)
    assert r5["status"] == "hard_fail" and not r5["checks"][4]["passed"]

    # 6. Template conformance missing required flow (hard)
    s6 = copy.deepcopy(clean)
    s6["flows"] = [f for f in s6["flows"] if f["key"] != "view_listing"]
    r6 = checks.run(s6, template=tm, today=T)
    assert r6["status"] == "hard_fail" and not r6["checks"][5]["passed"]

    # 7. Form without valid submit_flow & bad simulate_login persona (hard)
    s7 = copy.deepcopy(clean)
    next(p for p in s7["pages"] if p["type"] == "form")["form"]["submit_flow"] = "missing"
    s7["flows"][0]["steps"].append({"type": "simulate_login", "persona": "ghost"})
    r7 = checks.run(s7, template=tm, today=T)
    assert r7["status"] == "hard_fail" and not r7["checks"][6]["passed"]

    # 8. Contrast (soft)
    s8 = copy.deepcopy(clean)
    s8["branding"]["colors"]["text"] = "#777777"
    s8["branding"]["colors"]["background"] = "#888888"
    r8 = checks.run(s8, template=tm, today=T)
    assert r8["status"] == "soft_fail" and not r8["checks"][7]["passed"]


def test_poc_t88_wcag_contrast_math() -> None:
    assert round(contrast.contrast_ratio("#000000", "#FFFFFF"), 2) == 21.0
    assert 4.4 < contrast.contrast_ratio("#777777", "#FFFFFF") < 4.5
    assert contrast.contrast_ratio("#767676", "#FFFFFF") >= 4.5


@pytest.mark.django_db
def test_poc_t89_journey_effect_rule_fails_empty_toast_only_flow(seeded_templates: int) -> None:
    tm = templates.get("marketplace")
    s = good_spec("marketplace")
    fl = next(f for f in s["flows"] if f["key"] == "browse_listings")
    fl["steps"] = [{"type": "show_toast", "level": "info", "message": "Nothing happened"}]
    rep = checks.run(s, template=tm, today=date(2026, 12, 9))
    assert rep["status"] == "hard_fail" and not rep["checks"][5]["passed"]


@pytest.mark.django_db
def test_poc_t90_flow_checks_use_single_runtime_engine(seeded_templates: int) -> None:
    tm = templates.get("marketplace")
    s = good_spec("marketplace")
    orig = engine.run_flow

    def _fail_create(spec, flow_key, state, *, inputs=None, context=None):
        if flow_key == "create_listing":
            return engine.FlowResult(ok=False, effects=[], error={"step": 0, "reason": "patched_fail"})
        return orig(spec, flow_key, state, inputs=inputs, context=context)

    with mock.patch("crowdraise.poc.checks.code_checks.run_flow", side_effect=_fail_create):
        rep = checks.run(s, template=tm, today=date(2026, 12, 9))
    assert not rep["checks"][4]["passed"]
    assert "patched_fail" in rep["checks"][4]["findings"][0]["message"]
