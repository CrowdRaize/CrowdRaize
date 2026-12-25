"""AI field suggestions shared by the interview (ONBD-F03) and the CV import (ONBD-F04)."""

from typing import Any

import structlog

from crowdraise.onboarding.validation import ROLE_FIELDS, validate_fields
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

# The most sensitive basics are typed into the basics form only and never sent to an AI prompt.
EXCLUDED = frozenset({"phone", "date_of_birth"})

MEANINGS: dict[str, str] = {
    "full_name": "the person's full name",
    "country": "ISO 3166-1 alpha-2 code of the country they live in",
    "state": "two-letter US state code (only for US residents)",
    "headline": "one line, at most 120 characters, saying what they do",
    "background": "a short summary of their experience, at most 2,000 characters",
    "skills": "a list of short skill phrases, at most 30",
    "education": "list of {institution, degree, year}",
    "startup_history": "list of {name, role, years, outcome}; outcome: active, acquired, closed, exited or other",
    "links": "object with optional linkedin, website and github https URLs",
    "investor_type": "angel, vc, corporate or other",
    "industries": "industries of interest: fintech, healthtech, edtech, agritech, ecommerce, logistics, saas, ai_ml, "
    "cleantech, media, gaming, proptech, other",
    "stages": "startup stages of interest: idea, mvp, early_revenue, growth",
    "ticket_min_minor": "smallest cheque they write, in USD cents",
    "ticket_max_minor": "largest cheque they write, in USD cents",
    "currency": "ISO 4217 code of the cheque currency",
    "risk_appetite": "low, medium or high",
    "portfolio_history": "list of {company, year, amount_minor, currency} for past investments",
}


def suggestion_fields(role: str) -> tuple[str, ...]:
    """Fields the AI may suggest for a role: all of them except phone and date of birth."""
    return tuple(name for name in ROLE_FIELDS[role] if name not in EXCLUDED)


def field_meanings(role: str) -> dict[str, str]:
    return {name: MEANINGS[name] for name in suggestion_fields(role)}


def _clean_links(role: str, value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    kept: dict[str, str] = {}
    for key in ("linkedin", "website", "github"):
        raw = value.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        text = raw.strip()
        if text.lower().startswith("http://"):
            text = "https://" + text[7:]
        elif "://" not in text and "." in text:
            text = "https://" + text
        try:
            valid = validate_fields(role, {"links": {key: text}})["links"]
            if key in valid:
                kept[key] = valid[key]
        except DomainError:
            continue
    return kept


def clean(role: str, suggested: Any) -> dict[str, Any]:
    """Keep the suggested fields that pass the profile's own rules, each checked alone; log the names of the rest."""
    kept: dict[str, Any] = {}
    dropped: list[str] = []
    allowed = set(suggestion_fields(role))
    for name, value in (suggested if isinstance(suggested, dict) else {}).items():
        if name not in allowed:
            dropped.append(str(name))
            continue
        if name == "links":
            cleaned_links = _clean_links(role, value)
            if cleaned_links:
                kept["links"] = cleaned_links
            else:
                dropped.append("links")
            continue
        try:
            kept[name] = validate_fields(role, {name: value})[name]
        except DomainError:
            dropped.append(name)
    if dropped:
        logger.info("onboarding.suggestion_dropped", fields=sorted(dropped))
    return kept
