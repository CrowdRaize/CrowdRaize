"""Checks on the text the legal AI tasks return, and the one corrected retry they allow."""

import re
from collections.abc import Callable, Iterator
from typing import Any

from crowdraise.legal.constants import LEGAL_FORBIDDEN_WORDING
from crowdraise.platform.ai import AIResult
from crowdraise.platform.errors import DomainError

Block = dict[str, str]


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def wording_problems(output: Any) -> list[str]:
    text = " ".join(" ".join(_texts(output)).lower().replace("\u2019", "'").split())
    return [f'Never write "{phrase}".' for phrase in LEGAL_FORBIDDEN_WORDING if phrase in text]


def checked(call: Callable[[list[Block]], AIResult], check: Callable[[Any], list[str]]) -> AIResult:
    """`call(extra_blocks)` once, and once more with the problems when `check(output)` finds any (`502` after that)."""
    result = call([])
    problems = check(result.output)
    if not problems:
        return result
    result = call([{"source": "corrections", "content": "\n".join(problems)}])
    if check(result.output):
        raise DomainError("ai_invalid_output", "The AI returned an invalid answer.", 502)
    return result


def shorten(text: str, limit: int) -> str:
    """At most `limit` characters, cut after the last full sentence when there is one."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = [match.end() for match in re.finditer(r"[.!?](?=\s)", cut)]
    return cut[: ends[-1]] if ends else cut.rstrip()
