"""Profile completeness (ONBD-F01): weighted share of filled fields, with the list of what is still missing."""

from typing import Any

# (row name, weight) per role, in display order. The "location" row is `country`, plus `state` for US residents.
WEIGHTS: dict[str, tuple[tuple[str, int], ...]] = {
    "founder": (
        ("full_name", 10),
        ("location", 5),
        ("date_of_birth", 5),
        ("phone", 5),
        ("headline", 10),
        ("background", 20),
        ("skills", 10),
        ("education", 10),
        ("startup_history", 10),
        ("links", 15),
    ),
    "investor": (
        ("full_name", 10),
        ("location", 5),
        ("date_of_birth", 5),
        ("phone", 5),
        ("background", 15),
        ("investor_type", 10),
        ("industries", 10),
        ("stages", 10),
        ("ticket_range", 10),
        ("risk_appetite", 10),
        ("portfolio_history", 10),
    ),
    "engineer": (
        ("full_name", 10),
        ("location", 10),
        ("date_of_birth", 10),
        ("phone", 5),
        ("headline", 15),
        ("background", 20),
        ("skills", 20),
        ("links", 10),
    ),
}


def _text(value: Any) -> bool:
    return bool(str(value).strip()) if value is not None else False


def _filled(row: str, values: dict[str, Any]) -> bool:
    if row == "location":
        country = values.get("country")
        return _text(country) and (country != "US" or _text(values.get("state")))
    if row == "startup_history":
        return values.get("startup_history") is not None  # [] means "no previous startups" and counts
    if row == "ticket_range":
        return values.get("ticket_min_minor") is not None and values.get("ticket_max_minor") is not None
    value = values.get(row)
    if isinstance(value, str):
        return _text(value)
    return bool(value)


def _missing_name(row: str, values: dict[str, Any]) -> str:
    if row == "location":
        return "country" if not _text(values.get("country")) else "state"
    if row == "ticket_range":
        return "ticket_min_minor"
    return row


def compute(role: str, values: dict[str, Any]) -> tuple[int, list[str]]:
    """`(pct, missing_fields)` for a role's flat field values. Weights are whole numbers that add up to 100."""
    filled = 0
    missing: list[str] = []
    for row, weight in WEIGHTS[role]:
        if _filled(row, values):
            filled += weight
        else:
            missing.append(_missing_name(row, values))
    return int(filled + 0.5), missing
