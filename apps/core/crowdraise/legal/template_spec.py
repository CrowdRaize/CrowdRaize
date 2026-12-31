"""What a structured contract template may contain, and the check of all its rules (LEGAL-F02)."""

import re
from typing import Any

from crowdraise.deals.terms import TERM_KEYS

SUMMARY_TERM_KEYS = frozenset(TERM_KEYS)
DERIVED_KEYS = frozenset(
    {
        "startup_name",
        "founder_name",
        "investor_name",
        "platform_fee_investor_pct",
        "platform_fee_founder_pct",
        "contract_title",
    }
)
SCHEDULE_TERMS = {"schedule.funding": "funding_phases", "schedule.milestones": "milestones"}
REQUIRED_CLAUSE_KINDS = (
    "parties",
    "recitals",
    "investment_terms",
    "funding_schedule",
    "milestones_schedule",
    "confidentiality",
    "termination",
    "dispute_handling",
    "governing_law",
    "notices",
    "signatures",
)
CLAUSE_KINDS = (*REQUIRED_CLAUSE_KINDS, "other")
MAX_TEXT = 60_000
TOKEN = re.compile(r"\{\{\s*([a-z][a-z0-9_.]*)\s*\}\}")
_FREE_KEY = re.compile(r"^free_[a-z0-9_]{1,40}$")
_HTML = re.compile(r"</?[a-zA-Z][^>]*>")

Problem = dict[str, Any]


def tokens(text: str) -> set[str]:
    return set(TOKEN.findall(text))


def compose(clauses: list[dict[str, Any]]) -> str:
    """The template as one text. Drafting renders it, and the diff check compares against it."""
    return "\n\n".join(f"{clause['number']}. {clause['heading']}\n{clause['body']}" for clause in clauses)


def validate(clauses: list[dict[str, Any]], required_terms: list[str]) -> list[Problem]:
    """Every problem at once, so an admin sees all the fixes that are needed."""
    problems: list[Problem] = []

    def add(code: str, message: str, clause: str | None = None, key: str | None = None) -> None:
        problems.append({"code": code, "clause_number": clause, "key": key, "message": message})

    placed: set[str] = set()
    for index, clause in enumerate(clauses, start=1):
        number, body = str(clause.get("number", "")), str(clause.get("body", ""))
        free = list(clause.get("free_text_keys") or [])
        hints = clause.get("free_text_hints") or {}
        found = tokens(body)
        placed |= found
        if number != str(index):
            add("bad_numbering", f"Clause {index} must have the number {index}.", number)
        if not str(clause.get("heading", "")).strip() or not body.strip():
            add("empty_clause", "A clause needs a heading and a body.", number)
        if clause.get("kind") not in CLAUSE_KINDS:
            add("unknown_clause_kind", "This clause kind does not exist.", number)
        for key in sorted(found - SUMMARY_TERM_KEYS - DERIVED_KEYS - set(SCHEDULE_TERMS) - set(free)):
            add("unknown_placeholder", f"{key} is not a known term.", number, key)
        rest = TOKEN.sub("", body)
        if "{{" in rest or "}}" in rest:
            add("unknown_placeholder", "A placeholder is not written as {{term_key}}.", number)
        for key in free:
            if not _FREE_KEY.match(key) or key not in found or not str(hints.get(key, "")).strip():
                add("free_text_unused", f"{key} needs the free_ prefix, a place in the body and a hint.", number, key)
        if _HTML.search(body):
            add("html_not_allowed", "Write plain text without HTML tags.", number)
        for kind, token in (
            ("funding_schedule", "schedule.funding"),
            ("milestones_schedule", "schedule.milestones"),
        ):
            if clause.get("kind") == kind and token not in found:
                add("schedule_missing", f"This clause needs {{{{{token}}}}}.", number, token)
    kinds = {clause.get("kind") for clause in clauses}
    for kind in REQUIRED_CLAUSE_KINDS:
        if kind not in kinds:
            add("missing_clause_kind", f"A {kind} clause is required.", key=kind)
    placed_terms = placed_keys(placed)
    for key in required_terms:
        if key not in SUMMARY_TERM_KEYS:
            add("unknown_placeholder", f"{key} is not a known term.", key=key)
        elif key not in placed_terms and key != "instrument":
            add("required_term_unplaced", f"{key} is required but no clause uses it.", key=key)
    if "instrument" not in required_terms and "instrument" not in placed:
        add("required_term_unplaced", "The template must require or use the instrument.", key="instrument")
    if len(compose_safe(clauses)) > MAX_TEXT:
        add("too_long", f"The template is longer than {MAX_TEXT} characters.")
    return problems


def compose_safe(clauses: list[dict[str, Any]]) -> str:
    return "".join(f"{clause.get('heading', '')}{clause.get('body', '')}" for clause in clauses)


def placed_keys(found: set[str]) -> set[str]:
    """The summary terms a set of placeholders covers. Every amount is written with its currency."""
    keys = (found & SUMMARY_TERM_KEYS) | {term for token, term in SCHEDULE_TERMS.items() if token in found}
    return keys | {"currency"}
