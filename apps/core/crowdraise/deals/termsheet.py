"""The live term sheet (NEGO-F11): a deterministic, grouped view of the shared terms. No LLM, no network, no
randomness, and nothing private: only `Term` rows are read."""

from datetime import UTC, datetime
from typing import Any

import structlog
from django.db import connection, transaction

from crowdraise.deals import required, terms
from crowdraise.deals.format import format_money, format_multiple, format_pct, round_half_up
from crowdraise.deals.messages import iso
from crowdraise.deals.models import Deal, Term
from crowdraise.platform import rt

logger = structlog.get_logger(__name__)

SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Parties and instrument", ("instrument", "investment_amount", "currency")),
    (
        "Valuation and economics",
        (
            "pre_money_valuation",
            "equity_pct",
            "valuation_cap",
            "discount_pct",
            "profit_share_pct",
            "distribution_frequency",
            "distribution_ratio_pct",
        ),
    ),
    ("Funding", ("funding_mode", "funding_phases")),
    ("Milestones", ("milestones",)),
    ("Investor rights", ("board_seat", "information_rights", "pro_rata_rights", "liquidation_preference", "vesting")),
    ("Term and law", ("cooling_off_days", "governing_law", "other_terms")),
)
MONEY_KEYS = frozenset({"investment_amount", "pre_money_valuation", "valuation_cap"})
PCT_KEYS = frozenset({"equity_pct", "discount_pct", "profit_share_pct", "distribution_ratio_pct"})
BOOL_KEYS = frozenset({"board_seat", "information_rights", "pro_rata_rights"})
ENUM_LABELS = {
    "equity": "Equity",
    "safe": "SAFE",
    "convertible_note": "Convertible note",
    "revenue_share": "Revenue share",
    "lump_sum": "Lump sum",
    "phased": "Phased funding",
    "monthly": "Monthly",
    "quarterly": "Quarterly",
    "annually": "Annually",
}
NOT_PROPOSED = "Not yet proposed"
assert {k for _, keys in SECTIONS for k in keys} == set(terms.TERM_KEYS)  # noqa: S101 - every term has a place


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def display(key: str, value: Any, currency: str) -> tuple[str, list[dict[str, Any]] | None]:
    """`(value_display, rows)`; rows only for funding phases and milestones."""
    if key in MONEY_KEYS:
        return format_money(value, currency), None
    if key in PCT_KEYS:
        return format_pct(value), None
    if key == "liquidation_preference":
        return format_multiple(value), None
    if key == "cooling_off_days":
        return _plural(int(value), "day"), None
    if key in BOOL_KEYS:
        return ("Yes" if value else "No"), None
    if key == "governing_law":
        return terms.US_STATE_NAMES.get(str(value), str(value)), None
    if key == "funding_phases":
        total = sum(int(row["amount"]) for row in value)
        rows = [
            {"seq": r["seq"], "amount_display": format_money(r["amount"], currency), "due_date": r["due_date"]}
            for r in value
        ]
        return f"{_plural(len(value), 'phase')} totalling {format_money(total, currency)}", rows
    if key == "milestones":
        total = sum(int(row["release_amount"]) for row in value)
        rows = [
            {
                "seq": r["seq"],
                "title": r["title"],
                "description": r.get("description", ""),
                "release_amount_display": format_money(r["release_amount"], currency),
                "due_date": r["due_date"],
            }
            for r in value
        ]
        return f"{_plural(len(value), 'milestone')} totalling {format_money(total, currency)}", rows
    if key == "other_terms":
        return "; ".join(str(v) for v in value), None
    if isinstance(value, str):
        return ENUM_LABELS.get(value, value), None
    return str(value), None


def _item(key: str, term: Term | None, currency: str, is_required: bool) -> dict[str, Any]:
    base: dict[str, Any] = {"key": key, "label": terms.TERM_SPECS[key].label, "required": is_required}
    if term is None:
        return {
            **base,
            "state": "missing",
            "value": None,
            "value_display": NOT_PROPOSED,
            "version": None,
            "founder_agreed": False,
            "investor_agreed": False,
        }
    shown, rows = display(key, term.value, currency)
    item = {
        **base,
        "state": term.state,
        "value": term.value,
        "value_display": shown,
        "version": term.version,
        "founder_agreed": term.founder_agreed_version == term.version,
        "investor_agreed": term.investor_agreed_version == term.version,
    }
    if rows is not None:
        item["rows"] = rows
    return item


def build(deal: Deal) -> dict[str, Any]:
    rows = {t.key: t for t in Term.objects.filter(deal=deal)}  # one query
    instrument = rows["instrument"].value if "instrument" in rows else None
    funding_mode = rows["funding_mode"].value if "funding_mode" in rows else None
    currency = rows["currency"].value if "currency" in rows else "USD"
    needed = required.required_keys(instrument, funding_mode)
    needed_keys = {member for key in needed for member in required.members(key)}
    sections = []
    for title, keys in SECTIONS:
        items = [_item(k, rows.get(k), currency, k in needed_keys) for k in keys if k in rows or k in needed_keys]
        if items:
            sections.append({"title": title, "items": items})
    confirmed = {k: t.value for k, t in rows.items() if t.state == "confirmed"}
    open_keys = required.missing_required(confirmed, instrument=instrument, funding_mode=funding_mode)
    done = len(needed) - len(open_keys)
    return {
        "deal_id": str(deal.pk),
        "generated_at": iso(datetime.now(UTC)),
        "currency": currency,
        "sections": sections,
        "completeness_pct": round_half_up(done, len(needed)),
        "open_required_keys": open_keys,
    }


# --- push on change -------------------------------------------------------------------------------------------


class _Push:
    """The after-commit push of one deal's term sheet. Its identity lets a transaction register it only once."""

    def __init__(self, deal_id: Any) -> None:
        self.deal_id = deal_id

    def __call__(self) -> None:
        try:
            deal = Deal.objects.filter(pk=self.deal_id).first()
            if deal is not None:
                rt.publish(f"room:{deal.pk}", "termsheet.updated", {"termsheet": build(deal)})
        except Exception:
            logger.exception("deals.termsheet_push_failed", deal_id=str(self.deal_id))


def on_term_change(deal: Deal, term: Term, kind: str, previous: dict[str, Any] | None) -> None:
    """Term change hook: one `termsheet.updated` per transaction and deal, built after commit."""
    if any(isinstance(entry[1], _Push) and entry[1].deal_id == deal.pk for entry in connection.run_on_commit):
        return
    transaction.on_commit(_Push(deal.pk))


def register() -> None:
    terms.register_change_hook(on_term_change)
