"""Pure field validation for role profiles (ONBD-F01 and the preference rules of ONBD-F05).

`validate_fields(role, data)` returns cleaned values or raises one `400 validation_error` that lists every bad field.
"""

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

from django.conf import settings
from django.utils import timezone

from crowdraise.onboarding.constants import (
    COUNTRIES,
    INDUSTRIES,
    INVESTOR_TYPES,
    RISK_APPETITES,
    STAGES,
    STARTUP_OUTCOMES,
    US_STATES,
)
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError

BASICS = ("full_name", "country", "state", "phone", "date_of_birth")
ROLE_FIELDS: dict[str, tuple[str, ...]] = {
    "founder": (*BASICS, "headline", "background", "skills", "education", "startup_history", "links"),
    "investor": (
        *BASICS,
        "background",
        "investor_type",
        "industries",
        "stages",
        "ticket_min_minor",
        "ticket_max_minor",
        "currency",
        "risk_appetite",
        "portfolio_history",
    ),
    "engineer": (*BASICS, "headline", "background", "skills", "links"),
}
PREFERENCE_FIELDS = (
    "industries",
    "stages",
    "ticket_min_minor",
    "ticket_max_minor",
    "currency",
    "risk_appetite",
)
ALL_FIELDS = frozenset(name for names in ROLE_FIELDS.values() for name in names)
MIN_AGE = 18
UNDER_AGE_MESSAGE = "You must be at least 18 to use CrowdRaise."


class Invalid(Exception):  # noqa: N818 - control flow inside this module
    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _string(value: Any, message: str, *, max_len: int, min_len: int = 0) -> str:
    if not isinstance(value, str):
        raise Invalid(message)
    text = value.strip()
    if not min_len <= len(text) <= max_len:
        raise Invalid(message)
    return text


def full_name(value: Any) -> str:
    return _string(value, "Enter your full name (2 to 120 characters).", min_len=2, max_len=120)


def country(value: Any) -> str:
    code = value.strip().upper() if isinstance(value, str) else ""
    if code not in COUNTRIES:
        raise Invalid("Enter a valid two-letter country code.")
    return code


def state(value: Any) -> str:
    if value is None:
        return ""
    code = value.strip().upper() if isinstance(value, str) else None
    if code is None or (code and code not in US_STATES):
        raise Invalid("Enter a valid US state code.")
    return code


_PHONE_NOISE = re.compile(r"[\s\-().]")
_PHONE = re.compile(r"^\+[1-9]\d{6,14}$")


def phone(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise Invalid("Enter a valid phone number.")
    digits = _PHONE_NOISE.sub("", value)
    if re.fullmatch(r"\d{10}", digits):
        digits = f"+1{digits}"
    if not _PHONE.fullmatch(digits):
        raise Invalid("Enter a valid phone number, for example +14155550123.")
    return digits


def today() -> date:
    return timezone.now().date()


def date_of_birth(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise Invalid("Enter your date of birth as YYYY-MM-DD.")
    try:
        born = date.fromisoformat(value.strip())
    except ValueError:
        raise Invalid("Enter a valid date of birth.") from None
    now = today()
    if born > now:
        raise Invalid("Date of birth can't be in the future.")
    age = now.year - born.year - ((now.month, now.day) < (born.month, born.day))
    if age < MIN_AGE:
        raise Invalid(UNDER_AGE_MESSAGE, "under_age")
    return born.isoformat()


def headline(value: Any) -> str:
    return _string(value, "Use at most 120 characters.", max_len=120)


def background(value: Any) -> str:
    return _string(value, "Use at most 2,000 characters.", max_len=2000)


def skills(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > 30:
        raise Invalid("Add up to 30 skills.")
    seen: set[str] = set()
    result: list[str] = []
    for item in value:
        text = _string(item, "Each skill must be 1 to 40 characters.", min_len=1, max_len=40)
        if text.lower() not in seen:
            seen.add(text.lower())
            result.append(text)
    return result


def _object(item: Any, allowed: tuple[str, ...], message: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise Invalid(message)
    unknown = sorted(set(item) - set(allowed))
    if unknown:
        raise Invalid(f"Unknown key: {unknown[0]}.")
    return item


def education(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 10:
        raise Invalid("Add up to 10 education entries.")
    result = []
    for raw in value:
        item = _object(raw, ("institution", "degree", "year"), "Each education entry must be an object.")
        row: dict[str, Any] = {
            "institution": _string(
                item.get("institution"), "Institution is required (1 to 200 characters).", min_len=1, max_len=200
            ),
            "degree": _string(item.get("degree", ""), "Degree can have at most 200 characters.", max_len=200),
        }
        if item.get("year") is not None:
            year = item["year"]
            if not _is_int(year) or not 1950 <= year <= today().year + 6:
                raise Invalid(f"Year must be between 1950 and {today().year + 6}.")
            row["year"] = year
        result.append(row)
    return result


def _years(value: Any) -> float:
    try:
        number = Decimal(str(value)) if not isinstance(value, bool) else None
    except InvalidOperation:
        number = None
    if number is None or not Decimal(0) <= number <= Decimal(60) or (number * 2) % 1 != 0:
        raise Invalid("Years must be between 0 and 60 in steps of 0.5.")
    return float(number)


def startup_history(value: Any) -> list[dict[str, Any]] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 20:
        raise Invalid("Add up to 20 previous startups.")
    result = []
    for raw in value:
        item = _object(raw, ("name", "role", "years", "outcome"), "Each startup must be an object.")
        row: dict[str, Any] = {
            "name": _string(
                item.get("name"), "Startup name is required (1 to 200 characters).", min_len=1, max_len=200
            ),
            "role": _string(item.get("role", ""), "Role can have at most 100 characters.", max_len=100),
        }
        if item.get("years") is not None:
            row["years"] = _years(item["years"])
        if item.get("outcome") not in (None, ""):
            if item["outcome"] not in STARTUP_OUTCOMES:
                raise Invalid(f"Outcome must be one of: {', '.join(STARTUP_OUTCOMES)}.")
            row["outcome"] = item["outcome"]
        result.append(row)
    return result


def links(value: Any) -> dict[str, str]:
    item = _object(value, ("linkedin", "website", "github"), "Links must be an object.")
    result: dict[str, str] = {}
    for key, raw in item.items():
        if raw in (None, ""):
            continue
        text = _string(raw, f"Enter a valid https link for {key}.", min_len=1, max_len=300)
        parsed = urlparse(text)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host:
            raise Invalid(f"Enter a valid https link for {key}.")
        if key == "linkedin" and not (host == "linkedin.com" or host.endswith(".linkedin.com")):
            raise Invalid("Enter a linkedin.com link.")
        if key == "github" and not (host == "github.com" or host.endswith(".github.com")):
            raise Invalid("Enter a github.com link.")
        result[key] = text
    return result


def investor_type(value: Any) -> str:
    if value == "" or value in INVESTOR_TYPES:
        return str(value)
    raise Invalid(f"Choose one of: {', '.join(INVESTOR_TYPES)}.")


def _choice_list(
    value: Any, allowed: tuple[str, ...], *, low: int, high: int, count_message: str, unknown: str
) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise Invalid(count_message)
    unique = set(value)
    if not low <= len(unique) <= high:
        raise Invalid(count_message)
    if not unique <= set(allowed):
        raise Invalid(unknown)
    return [v for v in allowed if v in unique]  # stored in the order of the constant


def industries(value: Any) -> list[str]:
    return _choice_list(
        value,
        INDUSTRIES,
        low=1,
        high=10,
        count_message="Choose between 1 and 10 industries.",
        unknown="Unknown industry.",
    )


def stages(value: Any) -> list[str]:
    return _choice_list(
        value, STAGES, low=1, high=4, count_message="Choose at least one stage.", unknown="Unknown stage."
    )


def ticket_min_minor(value: Any) -> int | None:
    if value is None:
        return None
    if not _is_int(value) or value <= 0:
        raise Invalid("Minimum must be more than 0.")
    return int(value)


def ticket_max_minor(value: Any) -> int | None:
    if value is None:
        return None
    if not _is_int(value) or value <= 0:
        raise Invalid("Maximum must be at least the minimum.")
    return int(value)


def currency(value: Any) -> str:
    try:
        code = money.validate_currency(value.strip().upper() if isinstance(value, str) else value)
    except DomainError:
        raise Invalid("Enter a valid 3-letter currency code.") from None
    if tuple(settings.FINANCIAL_SUPPORTED_COUNTRIES) == ("US",) and code != "USD":
        raise Invalid("Only US dollars are supported.")
    return code


def risk_appetite(value: Any) -> str:
    if value in RISK_APPETITES:
        return str(value)
    raise Invalid("Choose your risk appetite.")


def portfolio_history(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or len(value) > 50:
        raise Invalid("Add up to 50 portfolio entries.")
    result = []
    for raw in value:
        item = _object(raw, ("company", "year", "amount_minor", "currency"), "Each portfolio entry must be an object.")
        row: dict[str, Any] = {
            "company": _string(
                item.get("company"), "Company is required (1 to 200 characters).", min_len=1, max_len=200
            )
        }
        if item.get("year") is not None:
            year = item["year"]
            if not _is_int(year) or not 1950 <= year <= today().year:
                raise Invalid(f"Year must be between 1950 and {today().year}.")
            row["year"] = year
        if item.get("amount_minor") is not None:
            amount = item["amount_minor"]
            if not _is_int(amount) or amount <= 0:
                raise Invalid("Amount must be more than 0.")
            row["amount_minor"] = amount
            try:
                row["currency"] = money.validate_currency(str(item.get("currency") or ""))
            except DomainError:
                raise Invalid("A valid currency is required when an amount is given.") from None
        result.append(row)
    return result


VALIDATORS: dict[str, Callable[[Any], Any]] = {
    "full_name": full_name,
    "country": country,
    "state": state,
    "phone": phone,
    "date_of_birth": date_of_birth,
    "headline": headline,
    "background": background,
    "skills": skills,
    "education": education,
    "startup_history": startup_history,
    "links": links,
    "investor_type": investor_type,
    "industries": industries,
    "stages": stages,
    "ticket_min_minor": ticket_min_minor,
    "ticket_max_minor": ticket_max_minor,
    "currency": currency,
    "risk_appetite": risk_appetite,
    "portfolio_history": portfolio_history,
}


def validate_fields(role: str, data: dict[str, Any], *, current: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cleaned values for `data`. `current` (the stored flat values) lets cross-field rules use the side that is not in
    the request: US needs a state, a non-US country clears it, and the ticket maximum must reach the minimum."""
    if role not in ROLE_FIELDS:
        raise DomainError("forbidden_role", "Your account type can't do this.", 403)
    errors: dict[str, list[str]] = {}
    codes: dict[str, str] = {}
    cleaned: dict[str, Any] = {}
    for name, value in data.items():
        if name not in ALL_FIELDS:
            errors[name] = ["Unknown field."]
        elif name not in ROLE_FIELDS[role]:
            errors[name] = [f"This field is not part of a {role} profile."]
        else:
            try:
                cleaned[name] = VALIDATORS[name](value)
            except Invalid as exc:
                errors[name] = [exc.message]
                if exc.code:
                    codes[name] = exc.code
    _cross_checks(cleaned, current, errors)
    if errors:
        details: dict[str, Any] = {"fields": errors}
        if codes:
            details["codes"] = codes
        raise DomainError("validation_error", "Invalid input.", 400, details)
    return cleaned


def _cross_checks(cleaned: dict[str, Any], current: dict[str, Any] | None, errors: dict[str, list[str]]) -> None:
    stored = current or {}
    if ("country" in cleaned or "state" in cleaned) and "country" not in errors and "state" not in errors:
        merged_country = cleaned.get("country", stored.get("country"))
        merged_state = cleaned.get("state", stored.get("state") or "")
        if merged_country and merged_country != "US":
            if cleaned.get("state"):
                errors["state"] = ["Leave the state empty outside the United States."]
            else:
                cleaned["state"] = ""
        elif merged_country == "US" and not merged_state and (current is not None or "state" in cleaned):
            errors["state"] = ["Choose your state."]
    if "ticket_min_minor" in cleaned or "ticket_max_minor" in cleaned:
        low = cleaned.get("ticket_min_minor", stored.get("ticket_min_minor"))
        high = cleaned.get("ticket_max_minor", stored.get("ticket_max_minor"))
        if low is not None and high is not None and high < low and "ticket_max_minor" not in errors:
            errors["ticket_max_minor"] = ["Maximum must be at least the minimum."]
