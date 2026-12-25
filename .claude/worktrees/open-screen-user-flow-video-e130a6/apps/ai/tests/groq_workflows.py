"""Synthetic workflow probes shared by HTTP integration tests and opt-in live evaluations."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.gateway.schemas import DataBlock, StructuredRequest

ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = ROOT / "packages/schemas"


@dataclass(frozen=True)
class Workflow:
    name: str
    request: StructuredRequest
    sample: dict[str, Any]


def block(source: str, value: Any) -> DataBlock:
    return DataBlock(source=source, content=json.dumps(value))


def probe(
    name: str,
    schema: str,
    variables: dict[str, Any],
    blocks: list[DataBlock],
    sample: dict[str, Any],
    *,
    task: str | None = None,
) -> Workflow:
    return Workflow(
        name,
        StructuredRequest(
            task=task or name,
            prompt_id=task or name,
            prompt_version="v1",
            schema_id=schema,
            input=variables,
            data_blocks=blocks,
        ),
        sample,
    )


def workflows() -> list[Workflow]:
    profile = {"full_name": "Maya Builder", "country": "US", "skills": ["Python"]}
    fields = {"full_name": "full name", "country": "country code", "skills": "skills", "headline": "headline"}
    sample_profile = {"suggested_fields": profile, "interview_complete": False}
    transcript = "My name is Maya Builder. I live in the US and know Python."
    variables = {"role": "founder", "fields": fields}
    funding = {"step_key": "funding_ask", "step_title": "Funding ask", "required_fields": ["amount_minor", "currency"]}
    pitch_text = "We are raising $125,000 USD."
    template = json.loads((ROOT / "apps/core/crowdraise/poc/templates/generic.json").read_text())
    requirements = {k: template[k] for k in ("required_pages", "required_flows", "min_records", "required_personas")}
    spec = template["default_spec"]
    context = {
        "name": "CampusCart",
        "problem": "Students struggle to find used textbooks in scattered group chats.",
        "solution": "A campus-specific searchable marketplace for used textbooks.",
        "target_users": "US university students",
        "business_model": "A fee on completed sales.",
        "stage": "pre-launch",
        "traction": None,
        "market_size": None,
        "team": [{"name": "Maya Builder", "role": "Founder", "background": "Software engineering"}],
    }
    cases = [
        probe(
            "onboarding_extract",
            "ai/profile_suggestion.founder.v1",
            variables,
            [block("transcript", transcript)],
            sample_profile,
        ),
        probe(
            "onboarding_cv_map",
            "ai/profile_suggestion.founder.v1",
            {**variables, "truncated": False},
            [block("cv_text", transcript)],
            sample_profile,
        ),
        probe(
            "pitch_step_extract",
            "pitch/step.funding_ask.v1",
            funding,
            [block("founder_answer", pitch_text)],
            {"amount_minor": 12500000, "currency": "USD"},
        ),
        probe(
            "pitch_turn",
            "pitch/turn.v1",
            {
                **funding,
                "step_question": "How much are you raising?",
                "step_goal": "Record amount and currency.",
                "followups_so_far": 0,
                "is_last_step": False,
            },
            [block("founder_message", pitch_text)],
            {
                "reply": "Thanks for the funding details.",
                "sufficient": True,
                "structured_answer": {"amount_minor": 12500000, "currency": "USD"},
                "draft_answer": {},
                "missing": [],
            },
        ),
        probe(
            "deal_summary_extract",
            "ai/deal_summary_extraction.v1",
            {},
            [
                block("deal_messages", [{"seq": 7, "body": "The investment amount is $125,000 USD."}]),
                block("wanted_keys", {"investment_amount": "integer USD cents", "valuation_cap": "integer USD cents"}),
                block("confirmed_terms", {}),
            ],
            {
                "fields": [
                    {
                        "term_key": "investment_amount",
                        "value": 12500000,
                        "source_seq": 7,
                        "evidence": "The investment amount is $125,000 USD.",
                    }
                ]
            },
        ),
        probe(
            "poc_spec_generate",
            "poc/poc_spec.v1",
            {
                "template_key": "generic",
                "template_default": spec,
                "requirements": requirements,
                "examples": [],
                "currency": "USD",
                "today": datetime.now(UTC).date().isoformat(),
                "retry_errors": [],
            },
            [block("project_context", context)],
            spec,
        ),
        probe(
            "poc_chat_patch",
            "ai/poc_chat_patch.v1",
            {
                "template_key": "generic",
                "requirements": requirements,
                "spec_sliced": False,
            },
            [block("current_spec", spec), block("user_instruction", "Change the product name to CampusCart.")],
            {
                "patch": [{"op": "replace", "path": "/branding/product_name", "value": "CampusCart"}],
                "summary": "Updated the product name.",
            },
        ),
    ]
    for kind in ("feasibility", "deck", "proposal", "summary"):
        schema = f"artifact/{kind}.v1"
        sample = json.loads((SCHEMAS / f"{schema}.json").read_text())["examples"][0]
        feas = json.loads((SCHEMAS / "artifact/feasibility.v1.json").read_text())["examples"][0]
        cases.append(
            probe(
                f"artifact_{kind}",
                schema,
                {"industry": "education", "stage": "pre-launch"},
                [
                    block("project_context", context),
                    block("feasibility", {}),
                    block("risks", feas["risks"]),
                ],
                sample,
            )
        )
    return cases


def check_facts(name: str, output: dict[str, Any]) -> None:
    """Independent checks on source facts, rather than exact prose matching."""
    if name in ("onboarding_extract", "onboarding_cv_map"):
        fields = output["suggested_fields"]
        assert fields["full_name"] == "Maya Builder" and fields["country"] == "US"
        assert "Python" in fields["skills"] and "headline" not in fields
        assert output["interview_complete"] is False
    elif name == "pitch_step_extract":
        assert output["amount_minor"] == 12500000 and output["currency"] == "USD"
    elif name == "pitch_turn":
        assert output["sufficient"] is True and output["missing"] == []
        assert output["structured_answer"]["amount_minor"] == 12500000
    elif name == "deal_summary_extract":
        assert len(output["fields"]) == 1
        field = output["fields"][0]
        assert (field["term_key"], field["value"], field["source_seq"]) == ("investment_amount", 12500000, 7)
    elif name == "poc_spec_generate":
        from poc_spec import validate

        assert output["template"] == "generic" and output["currency"] == "USD"
        assert not validate(output)
    elif name == "poc_chat_patch":
        assert output["patch"] == [{"op": "replace", "path": "/branding/product_name", "value": "CampusCart"}]
    elif name == "artifact_summary":
        assert output["traction"]["gap"] is True
