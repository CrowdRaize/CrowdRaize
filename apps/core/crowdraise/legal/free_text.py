"""The few AI-written sentences a structured template may ask for (LEGAL-F03). They can never hold a number."""

import json
import re
from typing import Any

from crowdraise.accounts.models import User
from crowdraise.contracts.models import Contract
from crowdraise.legal import ai_text
from crowdraise.legal.models import ContractTemplate
from crowdraise.platform import ai

MAX_CHARS = 500
_NUMBERS = re.compile(r"[\d$%]")


def hints_of(template: ContractTemplate) -> dict[str, str]:
    return {
        key: str((clause.get("free_text_hints") or {}).get(key, ""))
        for clause in template.clauses
        for key in clause.get("free_text_keys") or []
    }


def _values(output: Any) -> dict[str, str]:
    rows = output.get("values") if isinstance(output, dict) else None
    return {str(row.get("key")): str(row.get("text", "")).strip() for row in rows or []}


def write(contract: Contract, template: ContractTemplate, user: User) -> dict[str, str]:
    hints = hints_of(template)
    if not hints:
        return {}

    def problems(output: Any) -> list[str]:
        values = _values(output)
        found = ai_text.wording_problems(output)
        for key in hints:
            text = values.get(key, "")
            if not text or len(text) > MAX_CHARS:
                found.append(f"{key} needs 1 to {MAX_CHARS} characters.")
            elif _NUMBERS.search(text) or "{" in text or "}" in text:
                found.append(f"{key} must have no digits, $, % or braces.")
        return found

    startup = contract.startup
    about = {"name": startup.name, "industry": startup.industry, "stage": startup.stage}
    blocks = [
        {"source": "startup", "content": json.dumps(about, ensure_ascii=False)},
        {"source": "wanted_texts", "content": json.dumps(hints, ensure_ascii=False)},
    ]
    result = ai_text.checked(
        lambda extra: ai.structured(
            "contract_free_text",
            "contract_free_text",
            "v1",
            "legal/contract_free_text.v1",
            user=user,
            input={},
            data_blocks=[*blocks, *extra],
        ),
        problems,
    )
    values = _values(result.output)
    return {key: values[key] for key in hints}
