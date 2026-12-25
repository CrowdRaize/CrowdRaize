# ruff: noqa: E501 - each reason is one readable sentence kept on one line
"""Deterministic term checks (NEGO-F07): a table of rules that flag risky or below-market terms, per party.

Checks read shared data only (current terms and the startup's stage and industry). They never read positions or agent
outputs and never touch the network. Reasons are informational: they say what is above or below a figure, never what
to decide.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import structlog

from crowdraise.deals.constants import SEVERITIES
from crowdraise.deals.models import Deal, Term

logger = structlog.get_logger(__name__)

Terms = dict[str, Any]


@dataclass(frozen=True)
class CheckContext:
    terms: Terms
    stage: str | None
    industry: str | None

    def num(self, key: str) -> Decimal | None:
        value = self.terms.get(key)
        return Decimal(str(value)) if isinstance(value, int | str) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class Check:
    id: str
    parties: tuple[str, ...]  # "founder", "investor" or both
    severity: str
    term_keys: tuple[str, ...]
    applies: Callable[[CheckContext], bool]
    reason: Callable[[CheckContext], str]


def _gt(key: str, limit: str) -> Callable[[CheckContext], bool]:
    return lambda c: (v := c.num(key)) is not None and v > Decimal(limit)


def _lt(key: str, limit: str) -> Callable[[CheckContext], bool]:
    return lambda c: (v := c.num(key)) is not None and v < Decimal(limit)


def _implied_equity(c: CheckContext) -> Decimal | None:
    amount, pre = c.num("investment_amount"), c.num("pre_money_valuation")
    if amount is None or pre is None or pre + amount == 0:
        return None
    return amount / (pre + amount) * 100


def _c06(c: CheckContext) -> bool:
    equity, implied = c.num("equity_pct"), _implied_equity(c)
    return (
        c.terms.get("instrument") == "equity"
        and equity is not None
        and implied is not None
        and abs(implied - equity) > Decimal("0.5")
    )


def _sum_differs(rows_key: str, field: str) -> Callable[[CheckContext], bool]:
    def applies(c: CheckContext) -> bool:
        rows, amount = c.terms.get(rows_key), c.num("investment_amount")
        return isinstance(rows, list) and amount is not None and sum(int(r[field]) for r in rows) != int(amount)

    return applies


def _sum_of(rows_key: str, field: str) -> Callable[[CheckContext], int]:
    return lambda c: sum(int(r[field]) for r in c.terms.get(rows_key, []))


CHECKS: tuple[Check, ...] = (
    Check(
        "NEGO-C01",
        ("founder",),
        "high",
        ("equity_pct",),
        lambda c: c.stage in ("idea", "mvp") and _gt("equity_pct", "30")(c),
        lambda c: (
            f"The equity offered ({c.terms['equity_pct']}%) is above 30%, which is high for a startup at the {c.stage} stage."
        ),
    ),
    Check(
        "NEGO-C02",
        ("founder",),
        "medium",
        ("liquidation_preference",),
        _gt("liquidation_preference", "1.00"),
        lambda c: (
            f"A liquidation preference of {c.terms['liquidation_preference']}x is above the common 1x, so investors may be paid back more than their investment before others."
        ),
    ),
    Check(
        "NEGO-C03",
        ("investor",),
        "medium",
        ("discount_pct",),
        lambda c: c.terms.get("instrument") in ("safe", "convertible_note") and _lt("discount_pct", "10")(c),
        lambda c: (
            f"The discount ({c.terms['discount_pct']}%) is below 10%, which is lower than is common for this instrument."
        ),
    ),
    Check(
        "NEGO-C04",
        ("founder", "investor"),
        "high",
        ("funding_mode", "milestones"),
        lambda c: c.terms.get("funding_mode") == "phased" and "milestones" not in c.terms,
        lambda c: "Funding is phased but no milestones are set, so releases have nothing to be tied to.",
    ),
    Check(
        "NEGO-C05",
        ("investor",),
        "medium",
        ("cooling_off_days",),
        _lt("cooling_off_days", "7"),
        lambda c: (
            f"A cooling-off period of {c.terms['cooling_off_days']} days is shorter than 7 days, which may leave little time to reconsider."
        ),
    ),
    Check(
        "NEGO-C06",
        ("founder", "investor"),
        "medium",
        ("equity_pct", "pre_money_valuation", "investment_amount"),
        _c06,
        lambda c: (
            f"The investment amount and pre-money valuation imply about {_implied_equity(c):.1f}% equity, which differs from the {c.terms['equity_pct']}% in the terms."
        ),
    ),
    Check(
        "NEGO-C07",
        ("founder", "investor"),
        "high",
        ("funding_phases", "investment_amount"),
        _sum_differs("funding_phases", "amount"),
        lambda c: (
            f"The funding phases add up to {_sum_of('funding_phases', 'amount')(c)} but the investment amount is {c.terms['investment_amount']} (minor units)."
        ),
    ),
    Check(
        "NEGO-C08",
        ("founder", "investor"),
        "high",
        ("milestones", "investment_amount"),
        _sum_differs("milestones", "release_amount"),
        lambda c: (
            f"The milestone releases add up to {_sum_of('milestones', 'release_amount')(c)} but the investment amount is {c.terms['investment_amount']} (minor units)."
        ),
    ),
    Check(
        "NEGO-C09",
        ("founder",),
        "high",
        ("profit_share_pct",),
        lambda c: c.terms.get("instrument") == "revenue_share" and _gt("profit_share_pct", "50")(c),
        lambda c: (
            f"A profit share of {c.terms['profit_share_pct']}% is above 50%, so most profit would go to the investor."
        ),
    ),
    Check(
        "NEGO-C10",
        ("investor",),
        "low",
        ("vesting",),
        lambda c: (
            c.terms.get("instrument") == "equity"
            and c.num("investment_amount") is not None
            and "vesting" not in c.terms
        ),
        lambda c: "No vesting term is set for this equity deal.",
    ),
    Check(
        "NEGO-C11",
        ("founder", "investor"),
        "medium",
        ("valuation_cap", "discount_pct"),
        lambda c: (
            c.terms.get("instrument") in ("safe", "convertible_note")
            and "valuation_cap" not in c.terms
            and "discount_pct" not in c.terms
        ),
        lambda c: (
            "Neither a valuation cap nor a discount is set for this instrument, so the conversion price is not defined."
        ),
    ),
    Check(
        "NEGO-C12",
        ("founder", "investor"),
        "low",
        ("governing_law",),
        lambda c: c.num("investment_amount") is not None and "governing_law" not in c.terms,
        lambda c: "The investment amount is set but the governing law is not.",
    ),
)
BY_ID = {check.id: check for check in CHECKS}


def context_for(deal: Deal) -> CheckContext:
    values = dict(Term.objects.filter(deal=deal).values_list("key", "value"))
    return CheckContext(values, deal.startup.stage, deal.startup.industry)


def run_checks(deal: Deal, party: str) -> list[dict[str, Any]]:
    """The flags that apply to `party`, most severe first. Shared data only; counts are logged, never values."""
    ctx = context_for(deal)
    flags = [
        {
            "id": check.id,
            "term_key": check.term_keys[0],
            "term_keys": list(check.term_keys),
            "severity": check.severity,
            "reason": check.reason(ctx),
            "source": "rule",
        }
        for check in CHECKS
        if party in check.parties and check.applies(ctx)
    ]
    flags.sort(key=lambda f: (SEVERITIES.index(f["severity"]), f["id"]))
    logger.debug("deals.checks.run", deal_id=str(deal.pk), party=party, flags=len(flags))
    return flags
