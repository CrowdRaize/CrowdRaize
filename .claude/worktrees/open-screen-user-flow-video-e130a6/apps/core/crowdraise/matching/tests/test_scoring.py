# mypy: ignore-errors
"""MATCH-F01 tests: weighted scoring engine (MATCH-T01 .. MATCH-T17)."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from crowdraise.matching.constants import MATCH_DISCLAIMER, MATCH_WEIGHTS, MATCH_WEIGHTS_VERSION
from crowdraise.matching.scoring import InvestorPrefs, StartupFacts, inputs_hash, reasons_for, score, startup_hash
from crowdraise.onboarding.constants import INDUSTRIES, RISK_APPETITES, STAGES

from .conftest import assert_no_forbidden_wording


def _default_prefs(**overrides) -> InvestorPrefs:
    base = {
        "industries": ("fintech", "saas"),
        "stages": ("mvp", "early_revenue"),
        "ticket_min_minor": 2_500_000,
        "ticket_max_minor": 25_000_000,
        "currency": "USD",
        "risk_appetite": "medium",
    }
    base.update(overrides)
    return InvestorPrefs(**base)


def test_match_t01_worked_example():
    prefs = _default_prefs()
    startup = StartupFacts("fintech", "mvp", 50_000_000, "USD")
    res = score(prefs, startup)
    assert res.score == 65
    assert res.breakdown == {
        "industry": Decimal("1.000"),
        "stage": Decimal("1.000"),
        "range": Decimal("0.000"),
        "risk": Decimal("0.500"),
    }
    assert res.weights == MATCH_WEIGHTS
    assert res.weights_version == MATCH_WEIGHTS_VERSION
    assert res.neutral_factors == ()


def test_match_t02_worked_example_no_ticket_range():
    prefs = _default_prefs(ticket_min_minor=None, ticket_max_minor=None)
    startup = StartupFacts("fintech", "mvp", 50_000_000, "USD")
    res = score(prefs, startup)
    assert res.score == 78
    assert res.neutral_factors == ("range",)


def test_match_t03_industry_cases():
    s_in = StartupFacts("fintech", "mvp", 10_000_000, "USD")
    s_out = StartupFacts("gaming", "mvp", 10_000_000, "USD")
    s_none = StartupFacts(None, "mvp", 10_000_000, "USD")
    assert score(_default_prefs(), s_in).breakdown["industry"] == Decimal("1.000")
    assert score(_default_prefs(), s_out).breakdown["industry"] == Decimal("0.000")
    assert score(_default_prefs(industries=()), s_in).breakdown["industry"] == Decimal("0.500")
    assert score(_default_prefs(), s_none).breakdown["industry"] == Decimal("0.500")


def test_match_t04_stage_cases():
    s_in = StartupFacts("fintech", "mvp", 10_000_000, "USD")
    s_out = StartupFacts("fintech", "growth", 10_000_000, "USD")
    s_none = StartupFacts("fintech", None, 10_000_000, "USD")
    assert score(_default_prefs(), s_in).breakdown["stage"] == Decimal("1.000")
    assert score(_default_prefs(), s_out).breakdown["stage"] == Decimal("0.000")
    assert score(_default_prefs(stages=()), s_in).breakdown["stage"] == Decimal("0.500")
    assert score(_default_prefs(), s_none).breakdown["stage"] == Decimal("0.500")


def test_match_t05_range_boundaries():
    prefs = _default_prefs(ticket_min_minor=2_500_000, ticket_max_minor=25_000_000)
    assert score(prefs, StartupFacts("fintech", "mvp", 2_499_999, "USD")).breakdown["range"] == Decimal("0.000")
    assert score(prefs, StartupFacts("fintech", "mvp", 2_500_000, "USD")).breakdown["range"] == Decimal("1.000")
    assert score(prefs, StartupFacts("fintech", "mvp", 10_000_000, "USD")).breakdown["range"] == Decimal("1.000")
    assert score(prefs, StartupFacts("fintech", "mvp", 25_000_000, "USD")).breakdown["range"] == Decimal("1.000")
    assert score(prefs, StartupFacts("fintech", "mvp", 25_000_001, "USD")).breakdown["range"] == Decimal("0.000")


def test_match_t06_range_missing_values():
    assert score(_default_prefs(), StartupFacts("fintech", "mvp", None, "USD")).breakdown["range"] == Decimal("0.500")
    assert score(_default_prefs(ticket_min_minor=None), StartupFacts("fintech", "mvp", 5_000_000, "USD")).breakdown[
        "range"
    ] == Decimal("0.500")
    assert score(_default_prefs(ticket_max_minor=None), StartupFacts("fintech", "mvp", 5_000_000, "USD")).breakdown[
        "range"
    ] == Decimal("0.500")


def test_match_t07_cross_currency_range_is_neutral():
    res_eur = score(_default_prefs(currency="USD"), StartupFacts("fintech", "mvp", 10_000_000, "EUR"))
    assert res_eur.breakdown["range"] == Decimal("0.500")
    assert "range" in res_eur.neutral_factors

    res_none = score(_default_prefs(currency=None), StartupFacts("fintech", "mvp", 10_000_000, "USD"))
    assert res_none.breakdown["range"] == Decimal("0.500")
    assert "range" in res_none.neutral_factors


@pytest.mark.parametrize(
    ("appetite", "stage", "expected"),
    [
        ("low", "growth", Decimal("1.000")),
        ("low", "early_revenue", Decimal("0.500")),
        ("low", "mvp", Decimal("0.000")),
        ("low", "idea", Decimal("0.000")),
        ("medium", "growth", Decimal("0.500")),
        ("medium", "early_revenue", Decimal("1.000")),
        ("medium", "mvp", Decimal("0.500")),
        ("medium", "idea", Decimal("0.500")),
        ("high", "growth", Decimal("0.000")),
        ("high", "early_revenue", Decimal("0.500")),
        ("high", "mvp", Decimal("1.000")),
        ("high", "idea", Decimal("1.000")),
    ],
)
def test_match_t08_risk_matrix(appetite, stage, expected):
    res = score(_default_prefs(risk_appetite=appetite), StartupFacts("fintech", stage, 10_000_000, "USD"))
    assert res.breakdown["risk"] == expected
    assert "risk" not in res.neutral_factors


def test_match_t09_risk_missing():
    r1 = score(_default_prefs(risk_appetite=None), StartupFacts("fintech", "mvp", 10_000_000, "USD"))
    r2 = score(_default_prefs(risk_appetite="high"), StartupFacts("fintech", None, 10_000_000, "USD"))
    assert r1.breakdown["risk"] == Decimal("0.500") and "risk" in r1.neutral_factors
    assert r2.breakdown["risk"] == Decimal("0.500") and "risk" in r2.neutral_factors


def test_match_t10_all_missing():
    res = score(InvestorPrefs.from_preferences(None), StartupFacts(None, None, None, None))
    assert res.score == 50
    assert res.neutral_factors == ("industry", "stage", "range", "risk")


@given(
    industries=st.lists(st.sampled_from(INDUSTRIES), max_size=5),
    stages=st.lists(st.sampled_from(STAGES), max_size=4),
    tmin=st.one_of(st.none(), st.integers(min_value=0, max_value=100_000_000)),
    tmax=st.one_of(st.none(), st.integers(min_value=0, max_value=100_000_000)),
    appetite=st.one_of(st.none(), st.sampled_from(RISK_APPETITES)),
    s_ind=st.one_of(st.none(), st.sampled_from(INDUSTRIES)),
    s_stg=st.one_of(st.none(), st.sampled_from(STAGES)),
    s_ask=st.one_of(st.none(), st.integers(min_value=0, max_value=100_000_000)),
)
def test_match_t11_scoring_properties(industries, stages, tmin, tmax, appetite, s_ind, s_stg, s_ask):
    prefs = InvestorPrefs(tuple(industries), tuple(stages), tmin, tmax, "USD", appetite)
    facts = StartupFacts(s_ind, s_stg, s_ask, "USD")
    r1 = score(prefs, facts)
    r2 = score(prefs, facts)
    assert r1 == r2
    assert 0 <= r1.score <= 100
    assert sum(r1.weights.values()) == 100
    for val in r1.breakdown.values():
        assert val in {Decimal("0.000"), Decimal("0.500"), Decimal("1.000")}


def test_match_t12_half_up_rounding():
    # industry=1 (35), stage=1 (20), range=0.5 (12.5), risk=0.5 (10) -> 77.5 -> 78
    prefs = _default_prefs(ticket_min_minor=None, ticket_max_minor=None, risk_appetite="medium")
    res = score(prefs, StartupFacts("fintech", "mvp", 10_000_000, "USD"))
    assert res.score == 78


def test_match_t13_unknown_enums_raise():
    with pytest.raises(ValueError):
        score(_default_prefs(industries=("nope",)), StartupFacts("fintech", "mvp", 100, "USD"))
    with pytest.raises(ValueError):
        score(_default_prefs(risk_appetite="extreme"), StartupFacts("fintech", "mvp", 100, "USD"))
    with pytest.raises(ValueError):
        score(_default_prefs(), StartupFacts("fintech", "invalid_stage", 100, "USD"))


def test_match_t14_reasons_for_templates():
    prefs = _default_prefs()
    s_hit = StartupFacts("ai_ml", "early_revenue", 10_000_000, "USD")
    p_hit = _default_prefs(industries=("ai_ml",), stages=("early_revenue",), risk_appetite="medium")
    r_hit = score(p_hit, s_hit)
    lines_hit = reasons_for(r_hit, p_hit, s_hit)
    assert lines_hit == [
        "Industry matches your preferences (ai ml).",
        "Stage matches your preferences (early revenue).",
        "Funding ask USD 100,000.00 is within your ticket range USD 25,000.00–USD 250,000.00.",
        "Stage risk is medium and your risk appetite is medium (100% fit on this factor).",
    ]

    s_miss = StartupFacts("gaming", "growth", 50_000_000, "USD")
    r_miss = score(prefs, s_miss)
    lines_miss = reasons_for(r_miss, prefs, s_miss)
    assert lines_miss == [
        "Industry (gaming) is not in your preferred industries.",
        "Stage (growth) is not in your preferred stages.",
        "Funding ask USD 500,000.00 is outside your ticket range USD 25,000.00–USD 250,000.00.",
        "Stage risk is low and your risk appetite is medium (50% fit on this factor).",
    ]

    s_eur = StartupFacts(None, None, 10_000_000, "EUR")
    r_eur = score(InvestorPrefs.from_preferences(None), s_eur)
    lines_missing = reasons_for(r_eur, InvestorPrefs.from_preferences(None), s_eur)
    assert lines_missing == [
        "Not enough information to compare industry (counted as neutral).",
        "Not enough information to compare stage (counted as neutral).",
        "Not enough information to compare the funding ask with your ticket range (counted as neutral).",
        "Not enough information to compare risk appetite (counted as neutral).",
    ]

    r_cur = score(_default_prefs(currency="USD"), StartupFacts("fintech", "mvp", 10_000_000, "EUR"))
    assert reasons_for(r_cur, _default_prefs(currency="USD"), StartupFacts("fintech", "mvp", 10_000_000, "EUR"))[2] == (
        "Funding ask is in a different currency from your ticket range (counted as neutral)."
    )


def test_match_t15_forbidden_wording():
    assert_no_forbidden_wording(MATCH_DISCLAIMER)
    prefs = _default_prefs()
    s = StartupFacts("fintech", "mvp", 10_000_000, "USD")
    for line in reasons_for(score(prefs, s), prefs, s):
        assert_no_forbidden_wording(line)


def test_match_t16_hashes():
    p1 = _default_prefs(industries=("fintech", "saas"), stages=("mvp", "early_revenue"))
    p2 = _default_prefs(industries=("saas", "fintech"), stages=("early_revenue", "mvp"))
    p3 = _default_prefs(risk_appetite="high")
    assert inputs_hash(p1) == inputs_hash(p2)
    assert inputs_hash(p1) != inputs_hash(p3)

    s1 = StartupFacts("fintech", "mvp", 10_000_000, "USD")
    s2 = StartupFacts("fintech", "mvp", 10_000_001, "USD")
    assert startup_hash(s1) == startup_hash(StartupFacts("fintech", "mvp", 10_000_000, "USD"))
    assert startup_hash(s1) != startup_hash(s2)


def test_match_t17_purity_no_db_access(django_db_blocker):
    with django_db_blocker.block():
        res = score(_default_prefs(), StartupFacts("fintech", "mvp", 10_000_000, "USD"))
        assert res.score == 90
