# ruff: noqa: S101
"""Flow engine and JSONLogic allow-list unit tests (POC-T60)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from poc_spec import InMemoryState, run_flow
from poc_spec.jsonlogic import EngineError, OpBudget, evaluate

EXAMPLES_DIR = Path(__file__).resolve().parents[3] / "apps" / "core" / "crowdraise" / "poc" / "examples"


def _base_spec() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        (EXAMPLES_DIR / "marketplace" / "marketplace_01_craftbench.json").read_text(encoding="utf-8")
    )
    return data


def test_poc_t60_all_step_types_jsonlogic_budget_and_determinism() -> None:
    spec = _base_spec()
    # Add a flow covering compute, update_record, show_toast, simulate_payment, simulate_login, navigate
    spec["flows"].append(
        {
            "key": "full_test_flow",
            "label": "Full test flow",
            "trigger": {"type": "button", "page": "home"},
            "steps": [
                {"type": "compute", "assign_to": "total", "expr": {"+": [{"var": "inputs.qty"}, 2]}},
                {
                    "type": "update_record",
                    "entity": "listing",
                    "record": {"from": "context"},
                    "values": {"price": {"expr": {"var": "vars.total"}}},
                },
                {"type": "simulate_login", "persona": "buyer"},
                {"type": "simulate_payment", "amount": {"expr": {"var": "vars.total"}}, "label": "Booking fee"},
                {"type": "show_toast", "level": "success", "message": "Done"},
                {"type": "navigate", "page": "listings"},
            ],
        }
    )

    first_id = spec["sample_data"]["listing"][0]["id"]
    s1 = InMemoryState(copy.deepcopy(spec["sample_data"]))
    s2 = InMemoryState(copy.deepcopy(spec["sample_data"]))
    r1 = run_flow(spec, "full_test_flow", s1, inputs={"qty": 10}, context={"record_id": first_id})
    r2 = run_flow(spec, "full_test_flow", s2, inputs={"qty": 10}, context={"record_id": first_id})

    assert r1.ok and r1.effects == r2.effects
    types = [e["type"] for e in r1.effects]
    assert types == ["record_updated", "persona_changed", "payment_simulated", "toast", "navigate"]
    assert r1.effects[2]["amount"] == 12

    # Division by zero fails cleanly
    with pytest.raises(EngineError) as exc_div:
        evaluate({"/": [10, 0]}, {}, budget=OpBudget())
    assert exc_div.value.code == "division_by_zero"

    # Disallowed JSONLogic operator fails cleanly
    with pytest.raises(EngineError) as exc_op:
        evaluate({"log": ["hi"]}, {}, budget=OpBudget())
    assert exc_op.value.code == "operator_not_allowed"

    # 1,000-op budget exceeded (balanced tree of depth 10 -> >1000 ops)
    expr: object = 1
    for _ in range(10):
        expr = {"+": [expr, expr]}
    with pytest.raises(EngineError) as exc_bud:
        evaluate(expr, {}, budget=OpBudget())
    assert exc_bud.value.code == "op_budget_exceeded"

    # 21 steps rejected
    spec_21 = _base_spec()
    spec_21["flows"].append(
        {
            "key": "too_long",
            "label": "Too long",
            "trigger": {"type": "button", "page": "home"},
            "steps": [{"type": "show_toast", "level": "info", "message": f"s{i}"} for i in range(21)],
        }
    )
    r_21 = run_flow(spec_21, "too_long", InMemoryState(spec_21["sample_data"]))
    assert not r_21.ok and r_21.error is not None and r_21.error["reason"] == "too_many_steps"
