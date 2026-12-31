"""Deterministic checks of a contract version against the agreed terms (LEGAL-F04). No AI, no clock, no network."""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

MONEY_KEYS = ("investment_amount", "pre_money_valuation", "valuation_cap")
PCT_KEYS = ("equity_pct", "discount_pct", "profit_share_pct", "distribution_ratio_pct")
FEE_KEYS = {"investor_pct": "platform_fee_investor_pct", "founder_pct": "platform_fee_founder_pct"}
_MONEY = re.compile(r"(?:\bUSD\s?|\$\s?)(\d[\d,]*(?:\.\d+)?)")
_PCT = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)?)\s?(?:%|percent\b)")
_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


@dataclass
class Figures:
    """The amounts (in dollars), percentages and ISO dates of a text or of a set of terms."""

    money: set[Decimal] = field(default_factory=set)
    pct: set[Decimal] = field(default_factory=set)
    dates: set[str] = field(default_factory=set)


def figures_in(text: str) -> Figures:
    return Figures(
        {Decimal(value.rstrip(",").replace(",", "")) for value in _MONEY.findall(text)},
        {Decimal(value) for value in _PCT.findall(text)},
        set(_DATE.findall(text)),
    )


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def expected(terms: dict[str, Any]) -> list[tuple[str, str, Any]]:
    """`(term_key, kind, value)` for every number the parties agreed: money in minor units, percentages, dates."""
    rows: list[tuple[str, str, Any]] = [(key, "money", terms[key]) for key in MONEY_KEYS if terms.get(key) is not None]
    rows += [(key, "pct", terms[key]) for key in PCT_KEYS if terms.get(key) is not None]
    fees = terms.get("fees") or {}
    rows += [(name, "pct", fees[key]) for key, name in FEE_KEYS.items() if fees.get(key) is not None]
    for name, amount in (("funding_phases", "amount"), ("milestones", "release_amount")):
        for row in terms.get(name) or []:
            prefix = f"{name}[{row.get('seq')}]"
            rows.append((f"{prefix}.{amount}", "money", row.get(amount)))
            if row.get("due_date"):
                rows.append((f"{prefix}.due_date", "date", row["due_date"]))
    if terms.get("term_end_date"):
        rows.append(("term_end_date", "date", terms["term_end_date"]))
    return rows


def figures_of(terms: dict[str, Any], extra_pct: Iterable[str] = ()) -> Figures:
    found = Figures(pct={Decimal(value) for value in extra_pct})
    for _, kind, value in expected(terms):
        if kind == "money" and _is_int(value):
            found.money.add(Decimal(value) / 100)
        elif kind == "pct":
            found.pct.add(Decimal(str(value)))
        elif kind == "date":
            found.dates.add(str(value))
    return found


def unmatched_figures(clauses: list[dict[str, Any]], known: Figures) -> list[dict[str, str]]:
    """Amounts and percentages a clause states that are not in the deal. Quoted chat (`negotiated`) is left out."""
    rows = []
    for clause in clauses:
        if clause.get("category") == "negotiated":
            continue
        found = figures_in(str(clause.get("body", "")))
        stray = [f"USD {value:,.2f}" for value in sorted(found.money - known.money)]
        stray += [f"{value}%" for value in sorted(found.pct - known.pct)]
        rows += [{"clause_id": str(clause.get("id", "")), "value": value} for value in stray]
    return rows


def _valid(kind: str, value: Any) -> bool:
    if kind == "money":
        return _is_int(value)
    if kind == "date":
        try:
            return date.fromisoformat(str(value)).isoformat() == str(value)
        except ValueError:
            return False
    return True


def verify_numbers(
    terms: dict[str, Any], content: str, clauses: list[dict[str, Any]], *, extra_pct: Iterable[str] = ()
) -> dict[str, Any]:
    """Every agreed number is in the text (else a mismatch, which blocks approval and sending). `unmatched` lists
    figures in the clauses that are not in the deal: a party may add those, so they are shown but do not block."""
    text = figures_in(content)
    mismatches = []
    rows = expected(terms)
    for key, kind, value in rows:
        shown = str(value)
        if not _valid(kind, value):
            mismatches.append({"term_key": key, "expected": shown, "found": None, "reason": "value"})
            continue
        present = (
            Decimal(value) / 100 in text.money
            if kind == "money"
            else Decimal(shown) in text.pct
            if kind == "pct"
            else shown in text.dates
        )
        if not present:
            mismatches.append({"term_key": key, "expected": shown, "found": None, "reason": "not_in_text"})
    total = terms.get("investment_amount")
    for name, amount in (("funding_phases", "amount"), ("milestones", "release_amount")):
        amounts = [row.get(amount) for row in terms.get(name) or []]
        if amounts and _is_int(total) and all(_is_int(item) for item in amounts) and sum(amounts) != total:
            mismatches.append(
                {"term_key": f"{name}.sum", "expected": str(total), "found": str(sum(amounts)), "reason": "value"}
            )
    return {
        "passed": not mismatches,
        "mismatches": sorted(mismatches, key=lambda row: (str(row["term_key"]), str(row["reason"]))),
        "checked_count": len(rows),
        "unmatched": unmatched_figures(clauses, figures_of(terms, extra_pct)),
    }


def diff_text(expected_text: str, found: str) -> dict[str, Any]:
    """Where a rendered template and the stored text differ: hashes and an offset, never the text itself."""
    if expected_text == found:
        return {"passed": True, "differences": []}
    pairs = zip(expected_text, found, strict=False)
    offset = next((index for index, (a, b) in enumerate(pairs) if a != b), min(len(expected_text), len(found)))
    return {
        "passed": False,
        "differences": [
            {
                "kind": "changed",
                "expected_sha256": hashlib.sha256(expected_text.encode()).hexdigest(),
                "found_sha256": hashlib.sha256(found.encode()).hexdigest(),
                "first_difference_offset": offset,
            }
        ],
    }
