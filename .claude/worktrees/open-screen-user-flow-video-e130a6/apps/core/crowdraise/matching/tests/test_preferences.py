# mypy: ignore-errors
"""MATCH-F03 tests: matching preferences API (MATCH-T35 .. MATCH-T38)."""

import pytest

from crowdraise.events.models import OutboxEvent
from crowdraise.matching.models import MatchScore
from crowdraise.onboarding.constants import INDUSTRIES


@pytest.mark.django_db
def test_match_t35_get_preferences(investor, api):
    inv = investor()
    r = api(inv).get("/api/v1/matching/preferences")
    assert r.status_code == 200
    data = r.json()
    assert data["industries"] == ["fintech", "saas"]
    assert data["stages"] == ["mvp", "early_revenue"]
    assert data["ticket_min_minor"] == 2_500_000
    assert data["ticket_max_minor"] == 25_000_000
    assert data["currency"] == "USD"
    assert data["risk_appetite"] == "medium"
    assert isinstance(data["profile_completeness_pct"], int)
    assert data["profile_complete"] is (data["profile_completeness_pct"] == 100)
    assert isinstance(data["missing_fields"], list)


@pytest.mark.django_db(transaction=True)
def test_match_t36_put_preferences_emits_and_refreshes(investor, startup, api):
    inv = investor()
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    payload = {
        "industries": ["fintech", "saas"],
        "stages": ["mvp", "early_revenue"],
        "ticket_min_minor": 2_500_000,
        "ticket_max_minor": 25_000_000,
        "currency": "USD",
        "risk_appetite": "high",
    }
    r1 = api(inv).put("/api/v1/matching/preferences", payload, format="json")
    assert r1.status_code == 200
    assert r1.json()["risk_appetite"] == "high"
    assert OutboxEvent.objects.filter(type="profile.preferences_changed").count() == 1
    assert MatchScore.objects.get(investor=inv, startup=s).score == 100

    # Second PUT with identical values emits nothing new
    r2 = api(inv).put("/api/v1/matching/preferences", payload, format="json")
    assert r2.status_code == 200
    assert OutboxEvent.objects.filter(type="profile.preferences_changed").count() == 1


@pytest.mark.django_db
def test_match_t37_put_preferences_validation_errors(investor, api):
    inv = investor()
    base = {
        "industries": ["fintech"],
        "stages": ["mvp"],
        "ticket_min_minor": 1_000_000,
        "ticket_max_minor": 5_000_000,
        "currency": "USD",
        "risk_appetite": "medium",
    }
    cases = [
        ({**base, "ticket_min_minor": 10_000_000, "ticket_max_minor": 5_000_000}, "ticket_max_minor"),
        ({**base, "industries": []}, "industries"),
        ({**base, "industries": list(INDUSTRIES)[:11]}, "industries"),
        ({**base, "stages": ["bad_stage"]}, "stages"),
        ({**base, "risk_appetite": "extreme"}, "risk_appetite"),
        ({k: v for k, v in base.items() if k != "stages"}, "stages"),
        ({**base, "full_name": "Nope"}, "full_name"),
        ({**base, "currency": "EUR"}, "currency"),
    ]
    client = api(inv)
    for body, expected_field in cases:
        r = client.put("/api/v1/matching/preferences", body, format="json")
        assert r.status_code == 400, (body, r.content)
        err = r.json()["error"]
        assert err["code"] == "validation_error"
        assert expected_field in err["details"]["fields"], (expected_field, err)


@pytest.mark.django_db
def test_match_t38_preferences_permissions(founder, engineer, admin, api):
    for user in (founder, engineer, admin):
        for method in ("get", "put"):
            r = getattr(api(user), method)("/api/v1/matching/preferences")
            assert r.status_code == 403
            assert r.json()["error"]["code"] == "forbidden_role"

    r_anon = api(None).get("/api/v1/matching/preferences")
    assert r_anon.status_code == 401
    assert r_anon.json()["error"]["code"] == "unauthenticated"
