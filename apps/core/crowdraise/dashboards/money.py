"""The one place ledger postings become dashboard figures (DASH-F01 rule 3)."""

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from crowdraise.dashboards import readers

logger = logging.getLogger(__name__)
FOUNDER_RAISED_NET_OF_REFUNDS = True  # DASH-A3: flip to use gross "payments in".
FUNDED_KINDS = {"payment_in", "return_reversal"}


@dataclass
class ContractMoney:
    funded_minor: int = 0
    released_gross_minor: int = 0
    refunded_minor: int = 0
    held_minor: int = 0
    investor_fees_minor: int = 0
    founder_fees_minor: int = 0
    currency: str = "USD"

    @property
    def raised_minor(self) -> int:
        return self.funded_minor - self.refunded_minor if FOUNDER_RAISED_NET_OF_REFUNDS else self.funded_minor


def contract_money(contract_ids: Sequence[UUID]) -> dict[UUID, ContractMoney]:
    """Two grouped ledger reads for all contracts; contracts without postings get zeros."""
    out = {cid: ContractMoney() for cid in contract_ids}
    if not contract_ids:
        return out
    for cid, kind, _day, amount, currency in readers.ledger_sums(contract_ids, "held_payments"):
        m = out[cid]
        m.currency = currency
        m.held_minor += amount
        if kind in FUNDED_KINDS:
            m.funded_minor += amount
        elif kind == "release":
            m.released_gross_minor -= amount
        elif kind == "refund":
            m.refunded_minor -= amount
    for cid, kind, _day, amount, _currency in readers.ledger_sums(contract_ids, "platform_fees"):
        m = out[cid]
        if kind in FUNDED_KINDS | {"refund"}:
            m.investor_fees_minor += amount
        elif kind == "release":
            m.founder_fees_minor += amount
    for cid, m in out.items():
        if m.held_minor != m.funded_minor - m.released_gross_minor - m.refunded_minor:
            logger.error("dashboards.money_identity_broken", extra={"contract_id": str(cid)})
    return out


def daily_funding(contract_ids: Sequence[UUID], since: datetime) -> list[tuple[str, str, int]]:
    """(date, currency, net amount) per UTC day, ascending, non-zero days only."""
    totals: dict[tuple[str, str], int] = defaultdict(int)
    for _cid, kind, day, amount, currency in readers.ledger_sums(
        contract_ids, "held_payments", by_day=True, since=since
    ):
        if day is None:
            continue
        if kind in FUNDED_KINDS or (FOUNDER_RAISED_NET_OF_REFUNDS and kind == "refund"):
            totals[(day.isoformat(), currency)] += amount
    return [(d, cur, amt) for (d, cur), amt in sorted(totals.items()) if amt != 0]


def by_currency(pairs: Iterable[tuple[str, int]]) -> dict[str, int]:
    """Sum amounts per currency; different currencies are never added. Zero-only input gives `{}`."""
    out: dict[str, int] = defaultdict(int)
    for currency, amount in pairs:
        out[currency] += amount
    return {k: v for k, v in out.items() if v != 0} or {}


def add(maps: Iterable[Mapping[str, int]]) -> dict[str, Any]:
    return by_currency((cur, amt) for m in maps for cur, amt in m.items())
