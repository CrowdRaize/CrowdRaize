"""Which terms a deal needs before it can be summarised (NEGO-F11, module rule 10). Pure: no models, no I/O.

F12 (summary) and F13 (final review) import this module, so there is one definition of "required".
"""

from collections.abc import Mapping
from typing import Any

BASE_REQUIRED = (
    "instrument",
    "investment_amount",
    "currency",
    "funding_mode",
    "milestones",
    "cooling_off_days",
    "governing_law",
)
CAP_OR_DISCOUNT = "valuation_cap|discount_pct"  # satisfied by either key
_BY_INSTRUMENT: dict[str, tuple[str, ...]] = {
    "equity": ("pre_money_valuation", "equity_pct"),
    "safe": (CAP_OR_DISCOUNT,),
    "convertible_note": (CAP_OR_DISCOUNT,),
    "revenue_share": ("profit_share_pct", "distribution_frequency", "distribution_ratio_pct"),
}


def required_keys(instrument: str | None, funding_mode: str | None) -> tuple[str, ...]:
    """The required keys (the cap-or-discount group is one pseudo-key) for the current instrument and funding mode."""
    keys = list(BASE_REQUIRED)
    keys += _BY_INSTRUMENT.get(instrument or "", ())
    if funding_mode == "phased":
        keys.append("funding_phases")
    return tuple(keys)


def members(required_key: str) -> tuple[str, ...]:
    """The real term keys behind a required key."""
    return tuple(required_key.split("|"))


def missing_required(
    confirmed: Mapping[str, Any], *, instrument: str | None = None, funding_mode: str | None = None
) -> list[str]:
    """Required keys that are not among the confirmed terms (`confirmed` maps key to value).

    `instrument` and `funding_mode` default to the confirmed values; pass them to judge by the values currently on
    the table instead (the term sheet does)."""
    instrument = instrument if instrument is not None else confirmed.get("instrument")
    funding_mode = funding_mode if funding_mode is not None else confirmed.get("funding_mode")
    return [key for key in required_keys(instrument, funding_mode) if not any(m in confirmed for m in members(key))]
