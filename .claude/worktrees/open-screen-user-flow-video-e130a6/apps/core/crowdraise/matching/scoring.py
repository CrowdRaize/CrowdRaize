"""Pure, deterministic four-factor weighted scoring engine (MATCH-F01).

Worked example:
    - Investor: industries ("fintech", "saas"), stages ("mvp", "early_revenue"),
      ticket 2,500,000-25,000,000 USD minor, risk "medium".
    - Startup: "fintech", "mvp", ask 50,000,000 USD minor.
    - industry 1 -> 35; stage 1 -> 20; range 0 (ask above max) -> 0;
      risk `1 - |1 - 2| / 2 = 0.5` -> 10. Score = 65.
    - Same investor with no ticket range: range neutral -> 12.5;
      total 77.5 -> 78 (half-up).

    >>> result = score(InvestorPrefs.from_preferences(prefs), StartupFacts.from_startup(startup))
    >>> result.score
    65
    >>> result.breakdown
    {'industry': Decimal('1.000'), 'stage': Decimal('1.000'), 'range': Decimal('0.000'), 'risk': Decimal('0.500')}
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from crowdraise.onboarding.constants import INDUSTRIES, RISK_APPETITES, STAGES
from crowdraise.platform import money

from .constants import (
    APPETITE_LEVEL,
    FORBIDDEN_WORDING,
    MATCH_WEIGHTS,
    MATCH_WEIGHTS_VERSION,
    NEUTRAL,
    RISK_LEVEL_LABEL,
    STAGE_RISK,
)

if TYPE_CHECKING:
    from crowdraise.onboarding.profiles import InvestorPreferences

_BREAKDOWN_QUANT = Decimal("0.001")
_SCORE_QUANT = Decimal("1")
_INDUSTRY_SET = frozenset(INDUSTRIES)
_STAGE_SET = frozenset(STAGES)
_APPETITE_SET = frozenset(RISK_APPETITES)


@dataclass(frozen=True)
class InvestorPrefs:
    industries: tuple[str, ...]
    stages: tuple[str, ...]
    ticket_min_minor: int | None
    ticket_max_minor: int | None
    currency: str | None
    risk_appetite: str | None

    @classmethod
    def from_preferences(cls, p: InvestorPreferences | None) -> InvestorPrefs:
        if p is None:
            return cls(
                industries=(),
                stages=(),
                ticket_min_minor=None,
                ticket_max_minor=None,
                currency=None,
                risk_appetite=None,
            )
        return cls(
            industries=tuple(p.industries),
            stages=tuple(p.stages),
            ticket_min_minor=p.ticket_min_minor,
            ticket_max_minor=p.ticket_max_minor,
            currency=p.currency or None,
            risk_appetite=p.risk_appetite or None,
        )


@dataclass(frozen=True)
class StartupFacts:
    industry: str | None
    stage: str | None
    funding_ask_minor: int | None
    currency: str | None

    @classmethod
    def from_startup(cls, startup: Any) -> StartupFacts:
        return cls(
            industry=startup.industry or None,
            stage=startup.stage or None,
            funding_ask_minor=startup.funding_ask_minor,
            currency=startup.currency or None,
        )


@dataclass(frozen=True)
class ScoreResult:
    score: int
    breakdown: dict[str, Decimal]
    weights: dict[str, int]
    weights_version: str
    neutral_factors: tuple[str, ...]


def _validate_inputs(prefs: InvestorPrefs, startup: StartupFacts) -> None:
    for ind in prefs.industries:
        if ind not in _INDUSTRY_SET:
            raise ValueError(f"Unknown industry in investor preferences: {ind!r}")
    for stg in prefs.stages:
        if stg not in _STAGE_SET:
            raise ValueError(f"Unknown stage in investor preferences: {stg!r}")
    if prefs.risk_appetite is not None and prefs.risk_appetite not in _APPETITE_SET:
        raise ValueError(f"Unknown risk_appetite: {prefs.risk_appetite!r}")
    if startup.industry is not None and startup.industry not in _INDUSTRY_SET:
        raise ValueError(f"Unknown startup industry: {startup.industry!r}")
    if startup.stage is not None and startup.stage not in _STAGE_SET:
        raise ValueError(f"Unknown startup stage: {startup.stage!r}")


def _score_industry(prefs: InvestorPrefs, startup: StartupFacts) -> tuple[Decimal, bool]:
    if not prefs.industries or startup.industry is None:
        return NEUTRAL, True
    return (Decimal("1"), False) if startup.industry in prefs.industries else (Decimal("0"), False)


def _score_stage(prefs: InvestorPrefs, startup: StartupFacts) -> tuple[Decimal, bool]:
    if not prefs.stages or startup.stage is None:
        return NEUTRAL, True
    return (Decimal("1"), False) if startup.stage in prefs.stages else (Decimal("0"), False)


def _score_range(prefs: InvestorPrefs, startup: StartupFacts) -> tuple[Decimal, bool]:
    if prefs.ticket_min_minor is None or prefs.ticket_max_minor is None or startup.funding_ask_minor is None:
        return NEUTRAL, True
    if not prefs.currency or not startup.currency or prefs.currency != startup.currency:
        return NEUTRAL, True
    in_range = prefs.ticket_min_minor <= startup.funding_ask_minor <= prefs.ticket_max_minor
    return (Decimal("1"), False) if in_range else (Decimal("0"), False)


def _score_risk(prefs: InvestorPrefs, startup: StartupFacts) -> tuple[Decimal, bool]:
    if prefs.risk_appetite is None or startup.stage is None:
        return NEUTRAL, True
    diff = abs(APPETITE_LEVEL[prefs.risk_appetite] - STAGE_RISK[startup.stage])
    return Decimal("1") - Decimal(diff) / Decimal("2"), False


def score(prefs: InvestorPrefs, startup: StartupFacts) -> ScoreResult:
    """Compute the deterministic 0-100 weighted fit score and four-factor breakdown."""
    _validate_inputs(prefs, startup)

    factors = {
        "industry": _score_industry(prefs, startup),
        "stage": _score_stage(prefs, startup),
        "range": _score_range(prefs, startup),
        "risk": _score_risk(prefs, startup),
    }

    neutral_factors = tuple(name for name, (_, is_neutral) in factors.items() if is_neutral)
    breakdown = {name: value.quantize(_BREAKDOWN_QUANT, rounding=ROUND_HALF_UP) for name, (value, _) in factors.items()}
    weighted_sum = sum(
        (Decimal(MATCH_WEIGHTS[name]) * value for name, (value, _) in factors.items()),
        start=Decimal("0"),
    )
    final_score = int(weighted_sum.quantize(_SCORE_QUANT, rounding=ROUND_HALF_UP))

    return ScoreResult(
        score=final_score,
        breakdown=breakdown,
        weights=dict(MATCH_WEIGHTS),
        weights_version=MATCH_WEIGHTS_VERSION,
        neutral_factors=neutral_factors,
    )


def _display_enum(value: str) -> str:
    return value.replace("_", " ")


def _assert_no_forbidden_wording(sentences: list[str]) -> None:
    for sentence in sentences:
        lowered = sentence.lower()
        for term in FORBIDDEN_WORDING:
            if term in lowered:
                raise AssertionError(f"Forbidden wording {term!r} found in match reason: {sentence!r}")


def reasons_for(result: ScoreResult, prefs: InvestorPrefs, startup: StartupFacts) -> list[str]:
    """Build four factual, non-advisory English sentences explaining each factor."""
    reasons: list[str] = []

    # 1. industry
    if "industry" in result.neutral_factors or startup.industry is None:
        reasons.append("Not enough information to compare industry (counted as neutral).")
    elif result.breakdown["industry"] == Decimal("1.000"):
        reasons.append(f"Industry matches your preferences ({_display_enum(startup.industry)}).")
    else:
        reasons.append(f"Industry ({_display_enum(startup.industry)}) is not in your preferred industries.")

    # 2. stage
    if "stage" in result.neutral_factors or startup.stage is None:
        reasons.append("Not enough information to compare stage (counted as neutral).")
    elif result.breakdown["stage"] == Decimal("1.000"):
        reasons.append(f"Stage matches your preferences ({_display_enum(startup.stage)}).")
    else:
        reasons.append(f"Stage ({_display_enum(startup.stage)}) is not in your preferred stages.")

    # 3. range
    if "range" in result.neutral_factors:
        if (
            prefs.ticket_min_minor is not None
            and prefs.ticket_max_minor is not None
            and startup.funding_ask_minor is not None
            and prefs.currency
            and startup.currency
            and prefs.currency != startup.currency
        ):
            reasons.append("Funding ask is in a different currency from your ticket range (counted as neutral).")
        else:
            reasons.append(
                "Not enough information to compare the funding ask with your ticket range (counted as neutral)."
            )
    elif (
        startup.funding_ask_minor is None
        or startup.currency is None
        or prefs.ticket_min_minor is None
        or prefs.ticket_max_minor is None
        or prefs.currency is None
    ):
        reasons.append("Not enough information to compare the funding ask with your ticket range (counted as neutral).")
    else:
        ask_fmt = money.format(startup.funding_ask_minor, startup.currency)
        min_fmt = money.format(prefs.ticket_min_minor, prefs.currency)
        max_fmt = money.format(prefs.ticket_max_minor, prefs.currency)
        if result.breakdown["range"] == Decimal("1.000"):
            reasons.append(f"Funding ask {ask_fmt} is within your ticket range {min_fmt}–{max_fmt}.")
        else:
            reasons.append(f"Funding ask {ask_fmt} is outside your ticket range {min_fmt}–{max_fmt}.")

    # 4. risk
    if "risk" in result.neutral_factors or startup.stage is None or prefs.risk_appetite is None:
        reasons.append("Not enough information to compare risk appetite (counted as neutral).")
    else:
        stage_risk_label = RISK_LEVEL_LABEL[STAGE_RISK[startup.stage]]
        pct = int((result.breakdown["risk"] * Decimal("100")).quantize(_SCORE_QUANT, rounding=ROUND_HALF_UP))
        reasons.append(
            f"Stage risk is {stage_risk_label} and your risk appetite is "
            f"{prefs.risk_appetite} ({pct}% fit on this factor)."
        )

    _assert_no_forbidden_wording(reasons)
    return reasons


def inputs_hash(prefs: InvestorPrefs) -> str:
    """SHA-256 hex digest of canonical investor preferences and weights version."""
    payload = {
        "industries": sorted(prefs.industries),
        "stages": sorted(prefs.stages),
        "ticket_min_minor": prefs.ticket_min_minor,
        "ticket_max_minor": prefs.ticket_max_minor,
        "currency": prefs.currency,
        "risk_appetite": prefs.risk_appetite,
        "weights_version": MATCH_WEIGHTS_VERSION,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def startup_hash(startup_facts: StartupFacts) -> str:
    """SHA-256 hex digest of canonical startup facts and weights version."""
    payload = {
        "industry": startup_facts.industry,
        "stage": startup_facts.stage,
        "funding_ask_minor": startup_facts.funding_ask_minor,
        "currency": startup_facts.currency,
        "weights_version": MATCH_WEIGHTS_VERSION,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
