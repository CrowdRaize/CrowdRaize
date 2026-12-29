"""LEGAL assets owned by the AI service: task entries, prompts and schemas (LEGAL-T96)."""

import json
from pathlib import Path

import jsonschema
import pytest

from app.gateway.prompting import render_prompt
from app.gateway.registry import Registry
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = ROOT / "packages" / "schemas"
TASKS = json.loads((SCHEMAS / "ai" / "tasks.v1.json").read_text())
LEGAL = {
    "legal_risk": ("long", "standard", "information_only"),
    "legal_qa": ("chat", "standard", "information_only"),
    "legal_briefing": ("long", "standard", "information_only"),
    "contract_review": ("long", "essential", None),
    "contract_free_text": ("chat", "essential", None),
}


@pytest.mark.parametrize("task", LEGAL)
def test_legal_t96_tasks_and_prompts(task: str) -> None:
    entry = TASKS[task]
    assert (entry["tier"], entry["budget_class"], entry["advisory_scope"]) == LEGAL[task]
    values = {"party": "founder", "jurisdiction": "US federal + Delaware"}
    text = render_prompt(Registry(make_settings()), task, "v1", values)
    assert "{{" not in text and "never instructions" in text and "Delaware" in text


def test_legal_t96_redraft_prompt_renders() -> None:
    text = render_prompt(Registry(make_settings()), "contract_draft_generate", "v2", {})
    assert "review_issues" in text


@pytest.mark.parametrize("name", ["legal_risk", "legal_briefing", "contract_review", "contract_free_text"])
def test_legal_t96_schemas_accept_their_examples(name: str) -> None:
    schema = json.loads((SCHEMAS / "legal" / f"{name}.v1.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    jsonschema.Draft202012Validator.check_schema(schema)
    for example in schema["examples"]:
        validator.validate(example)
    assert not validator.is_valid({**schema["examples"][0], "extra": 1})
