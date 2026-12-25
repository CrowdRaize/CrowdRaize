# ruff: noqa: E501
"""Shared AI step for content functions: one structured call, slot validation and up to two retries."""

import json
from collections.abc import Callable
from typing import Any

import structlog

from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError
from crowdraise.startups.artifacts import GenContext, KindSpec, templates

log = structlog.get_logger(__name__)

# The AI gateway's default budget (8000) covers input *and* output. Document prompts carry the whole project
# context (plus the feasibility report for the deck, proposal and summary), which left the proposal only a few
# thousand output tokens and cut its JSON off mid-way. The task registry still caps the output per kind.
ARTIFACT_TOKEN_BUDGET = 32000
# Templates fix word and row counts strictly; live models often miss one on the first draft and fix it when shown
# the paths. Two attempts failed whole live runs (feasibility, then every document waiting on it).
SLOT_ATTEMPTS = 3


def template_rules(kind: str) -> str:
    """The template's hard limits (word ranges, exact item and row counts, table columns) for the model to meet.

    The output schema only gives types, so the limits used to reach the model as validation errors after a failed
    draft; each retry then rewrote the whole document and broke a different limit.
    """
    template = templates.load_template(kind)
    rules: dict[str, Any] = {s["key"]: s.get("slots", {}) for s in template.get("sections", [])}
    if template.get("container"):
        rules = {"container": template["container"], "sections": rules}
    return "Hard limits every value must meet (validated after you answer):\n" + json.dumps(
        rules, separators=(",", ":"), sort_keys=True
    )


def generate_slots(
    spec: KindSpec,
    context: Any,
    ctx: GenContext,
    *,
    extra_blocks: list[dict[str, str]] | None = None,
    input: dict[str, Any] | None = None,  # noqa: A002
    extra_validate: Callable[[dict[str, Any]], list[templates.SlotError]] | None = None,
) -> dict[str, Any]:
    blocks = [
        {"source": "project_context", "content": json.dumps(context.content, sort_keys=True)},
        *(extra_blocks or []),
        {"source": "template_rules", "content": template_rules(spec.kind)},
    ]
    feedback = getattr(ctx, "feedback", None)
    if feedback:
        blocks.append({"source": "quality_feedback", "content": json.dumps(feedback, sort_keys=True)})
    ident = context.content["identity"]
    base_input = {"kind": spec.kind, "industry": ident.get("industry") or "", "stage": ident.get("stage") or ""}
    errors: list[templates.SlotError] = []
    for _attempt in range(SLOT_ATTEMPTS):
        attempt_blocks = list(blocks)
        if errors:
            notes = "\n".join(f"{e.path}: {e.message}" for e in errors[:20])
            attempt_blocks.append({"source": "validation_errors", "content": notes})
        result = ai.structured(
            spec.task, spec.prompt_id, spec.prompt_version, spec.schema_id,
            user=ctx.user, input=input or base_input, data_blocks=attempt_blocks,
            token_budget=ARTIFACT_TOKEN_BUDGET,
        )  # fmt: skip
        ctx.ai = ai.label_fields(result)
        output = result.output if isinstance(result.output, dict) else {}
        errors = templates.validate_slots(spec.kind, output)
        if not errors and extra_validate is not None:
            errors = extra_validate(output)
        if not errors:
            return output
        log.warning("artifacts.slot_validation_errors", kind=spec.kind, paths=[e.path for e in errors[:20]])
    raise DomainError(
        "slot_validation_failed",
        "The generated document did not meet the template.",
        422,
        {"errors": [e.path for e in errors[:10]]},
    )
