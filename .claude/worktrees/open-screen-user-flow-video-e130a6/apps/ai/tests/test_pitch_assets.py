"""PITCH assets owned by the AI service: gold examples, prompts and task entries (PITCH-T67, T68)."""

import json
from pathlib import Path

import pytest

from app.gateway import examples
from app.gateway.prompting import render_prompt
from app.gateway.registry import Registry
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parents[3]
TASKS = json.loads((ROOT / "packages" / "schemas" / "ai" / "tasks.v1.json").read_text())
KINDS = ("feasibility", "deck", "proposal", "summary")


def test_pitch_t67_only_approved_examples_load() -> None:
    assert [e["sample"] for e in examples.select("feasibility", "fintech", "seed")] == ["ledgerlite"]
    assert (
        examples.select("deck", "agtech", "seed")[0]["sample"] == "ledgerlite"
    )  # farmpulse is unapproved, so never shown
    assert examples.render("summary", "fintech", "seed").startswith("## Gold examples")


def test_pitch_t68_calibration_paths_are_refused() -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        examples.select("../../evals/calibration/feasibility")
    for kind in KINDS:
        assert "calibration" not in examples.render(kind, "fintech", "seed").lower()


@pytest.mark.parametrize("kind", KINDS)
def test_pitch_assets_prompts_render_and_tasks_exist(kind: str) -> None:
    assert f"artifact_{kind}" in TASKS and TASKS["artifact_quality_check"]["budget_class"] == "reducible"
    registry = Registry(make_settings())
    text = render_prompt(registry, f"artifact_{kind}", "v1", {"kind": kind, "industry": "fintech", "stage": "seed"})
    assert "Gold examples" in text and "EXAMPLES_SLOT" not in text
