"""MATCH-F01 constants: scoring weights, risk mappings, and LI-11 compliance wording."""

from decimal import Decimal

MATCH_WEIGHTS: dict[str, int] = {
    "industry": 35,
    "stage": 20,
    "range": 25,
    "risk": 20,
}
if sum(MATCH_WEIGHTS.values()) != 100:
    raise RuntimeError("MATCH_WEIGHTS must sum to 100")

MATCH_WEIGHTS_VERSION = "w1"

NEUTRAL = Decimal("0.5")

APPETITE_LEVEL: dict[str, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
}

STAGE_RISK: dict[str, int] = {
    "idea": 2,
    "mvp": 2,
    "early_revenue": 1,
    "growth": 0,
}

RISK_LEVEL_LABEL: dict[int, str] = {
    2: "high",
    1: "medium",
    0: "low",
}

MATCH_HIGH_THRESHOLD = 80

MATCH_DISCLAIMER = "Match % reflects your stated preferences only. It is not investment advice."

FORBIDDEN_WORDING: tuple[str, ...] = (
    "recommend",
    "recommended",
    "top pick",
    "you should invest",
    "should invest",
    "best investment",
    "buy",
    "must invest",
    "guaranteed",
)
