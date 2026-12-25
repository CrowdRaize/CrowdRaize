# ruff: noqa: E501
"""The nine pitch steps and their JSON Schemas (`packages/schemas/pitch/step.<key>.v1.json`)."""

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any

from django.conf import settings
from jsonschema import Draft202012Validator


@dataclass(frozen=True)
class PitchStep:
    key: str
    title: str
    question: str
    goal: str


STEPS: tuple[PitchStep, ...] = (
    PitchStep("problem", "Problem", "What problem are you solving, and who has it?", "A clear problem, who has it, how they cope today and evidence it is real."),
    PitchStep("solution", "Solution", "What is your solution and how is it different?", "What the product does, its key features and how it differs from alternatives."),
    PitchStep("target_users", "Target users", "Who are your target users and where are they?", "Customer segments, geography and the first early adopters."),
    PitchStep("market", "Market", "How big is the market and who are your competitors?", "Market description, named competitors and the founder's own size estimates with their basis."),
    PitchStep("revenue_model", "Revenue model", "How will you make money, and what traction do you have?", "Revenue streams with pricing and any real traction numbers."),
    PitchStep("technology", "Technology", "What technology do you use and how far along is the build?", "Stack summary, build status and key dependencies."),
    PitchStep("team", "Team", "Who is on the team?", "Each member's name, role and background, and any gaps in the team."),
    PitchStep("funding_ask", "Funding ask", "How much are you raising and what will you spend it on?", "A funding amount in USD and, if given, a use of funds adding up to 100%."),
    PitchStep("equity_offered", "Equity offered", "How much equity are you offering for this round?", "The percentage of equity offered."),
)  # fmt: skip
KEYS: tuple[str, ...] = tuple(s.key for s in STEPS)
BY_KEY: dict[str, PitchStep] = {s.key: s for s in STEPS}
STRUCTURED_ONLY = ("funding_ask", "equity_offered")


@cache
def load_schema(key: str) -> dict[str, Any]:
    path = Path(settings.SCHEMAS_DIR) / "pitch" / f"step.{key}.v1.json"
    schema: dict[str, Any] = json.loads(path.read_text())
    return schema


def required_fields(key: str) -> list[str]:
    return list(load_schema(key)["required"])


def example(key: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(json.dumps(load_schema(key)["examples"][0]))
    return result


def validate(key: str, answer: Any) -> list[str]:
    """Error paths (never values) for a structured answer: schema errors plus the rules JSON Schema cannot say."""
    if not isinstance(answer, dict):
        return ["$"]
    errors = sorted(
        {
            ".".join(str(p) for p in e.absolute_path) or "$"
            for e in Draft202012Validator(load_schema(key)).iter_errors(answer)
        }
    )
    if errors:
        return errors
    if key == "funding_ask":
        funds = answer.get("use_of_funds") or []
        if funds and sum(Decimal(f["pct"]) for f in funds) != Decimal("100.00"):
            errors.append("use_of_funds")
    if key == "equity_offered":
        try:
            ok = Decimal("0") < Decimal(answer["equity_pct"]) <= Decimal("100")
        except InvalidOperation:
            ok = False
        if not ok:
            errors.append("equity_pct")
    return errors


def missing_required(key: str, answer: dict[str, Any]) -> list[str]:
    """Required fields that are absent or empty (used for `gaps[]`)."""
    return [f for f in required_fields(key) if answer.get(f) in (None, "", [], {}, 0)]
