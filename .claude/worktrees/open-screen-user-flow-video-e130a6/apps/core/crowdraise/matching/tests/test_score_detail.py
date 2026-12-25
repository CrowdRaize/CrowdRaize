# mypy: ignore-errors
"""MATCH-F06 tests: score detail endpoint (MATCH-T58 .. MATCH-T61)."""

import uuid

import pytest

from crowdraise.matching.constants import MATCH_DISCLAIMER, MATCH_WEIGHTS, MATCH_WEIGHTS_VERSION
from crowdraise.startups.models import ModerationState, StartupStatus


@pytest.mark.django_db
def test_match_t58_score_detail_for_visible_startup(investor, startup, api):
    inv = investor()
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=50_000_000)
    client = api(inv)

    feed_card = client.get("/api/v1/matching/feed").json()["results"][0]
    r = client.get(f"/api/v1/matching/startups/{s.pk}/score")
    assert r.status_code == 200
    d = r.json()
    assert d["startup_id"] == str(s.pk)
    assert d["score"] == 65 == feed_card["match_pct"]
    assert d["breakdown"] == {"industry": 1.0, "stage": 1.0, "range": 0.0, "risk": 0.5}
    assert d["weights"] == MATCH_WEIGHTS
    assert d["weights_version"] == MATCH_WEIGHTS_VERSION
    assert d["neutral_factors"] == []
    assert len(d["reasons"]) == 4
    assert d["disclaimer"] == MATCH_DISCLAIMER
    assert d["advisory_scope"] == "information_only"
    assert d["ai_generated"] is False


@pytest.mark.django_db
def test_match_t59_score_detail_visibility_and_permissions(investor, founder, startup, api):
    inv = investor()
    hidden_cases = [
        startup(status=StartupStatus.DRAFT).pk,
        startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.HIDDEN).pk,
        startup(status=StartupStatus.FUNDED).pk,
        startup(status=StartupStatus.CLOSED).pk,
        uuid.uuid4(),
    ]
    inv_client = api(inv)
    for sid in hidden_cases:
        r = inv_client.get(f"/api/v1/matching/startups/{sid}/score")
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"

    s_ok = startup()
    r_fnd = api(founder).get(f"/api/v1/matching/startups/{s_ok.pk}/score")
    assert r_fnd.status_code == 403
    assert r_fnd.json()["error"]["code"] == "forbidden_role"


@pytest.mark.django_db
def test_match_t60_score_detail_investor_without_preferences(investor, startup, api):
    inv = investor(None)
    s = startup()
    r = api(inv).get(f"/api/v1/matching/startups/{s.pk}/score")
    assert r.status_code == 200
    d = r.json()
    assert d["score"] == 50
    assert d["neutral_factors"] == ["industry", "stage", "range", "risk"]
    assert all("counted as neutral" in line for line in d["reasons"])


@pytest.mark.django_db
def test_match_t61_preferences_changed_then_detail_immediately(investor, startup, api):
    inv = investor()
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    client = api(inv)
    assert client.get(f"/api/v1/matching/startups/{s.pk}/score").json()["score"] == 90

    client.put(
        "/api/v1/matching/preferences",
        {
            "industries": ["fintech"],
            "stages": ["mvp"],
            "ticket_min_minor": 2_500_000,
            "ticket_max_minor": 25_000_000,
            "currency": "USD",
            "risk_appetite": "high",
        },
        format="json",
    )
    assert client.get(f"/api/v1/matching/startups/{s.pk}/score").json()["score"] == 100
