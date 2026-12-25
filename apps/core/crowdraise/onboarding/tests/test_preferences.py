# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T20 .. T23 (ONBD-F05): investor preferences."""

import dataclasses

import pytest

from crowdraise.accounts.models import Role
from crowdraise.onboarding import profiles
from crowdraise.onboarding.constants import INDUSTRIES, STAGES
from crowdraise.onboarding.tests.helpers import API, INVESTOR_PREFS, api, code, details, events_of, user_in

pytestmark = pytest.mark.django_db
PROFILE = f"{API}/profile"
PREFS = f"{API}/preferences"


def investor():
    return user_in(role=Role.INVESTOR)


def field_errors(client, body):
    r = client.patch(PROFILE, body, format="json")
    assert r.status_code == 400 and code(r) == "validation_error", r.content
    return details(r)["fields"]


def test_onbd_t20_preference_validation() -> None:
    client = api(investor())
    assert field_errors(client, {"industries": []})["industries"] == ["Choose between 1 and 10 industries."]
    assert "industries" in field_errors(client, {"industries": list(INDUSTRIES[:11])})
    assert field_errors(client, {"industries": ["underwater_basket_weaving"]})["industries"] == ["Unknown industry."]
    assert field_errors(client, {"stages": []})["stages"] == ["Choose at least one stage."]
    assert "stages" in field_errors(client, {"stages": [*STAGES, "ipo"]})
    assert field_errors(client, {"ticket_min_minor": 0})["ticket_min_minor"] == ["Minimum must be more than 0."]
    assert "ticket_max_minor" in field_errors(client, {"ticket_min_minor": 500, "ticket_max_minor": 100})
    assert "currency" in field_errors(client, {"currency": "EUR"})
    assert field_errors(client, {"risk_appetite": "reckless"})["risk_appetite"] == ["Choose your risk appetite."]
    client.patch(PROFILE, {"ticket_min_minor": 100, "ticket_max_minor": 200}, format="json")
    only_max = field_errors(client, {"ticket_max_minor": 50})  # compared with the stored minimum
    assert only_max["ticket_max_minor"] == ["Maximum must be at least the minimum."]


def test_onbd_t21_normalisation() -> None:
    client = api(investor())
    body = client.patch(
        PROFILE,
        {"industries": ["saas", "fintech", "saas"], "stages": ["growth", "idea", "idea"], "ticket_min_minor": 1000},
        format="json",
    ).json()["profile"]
    assert body["industries"] == ["fintech", "saas"]  # de-duplicated, ordered by the constants
    assert body["stages"] == ["idea", "growth"]
    assert body["ticket_min_minor"] == 1000 and isinstance(body["ticket_min_minor"], int)
    assert field_errors(client, {"ticket_min_minor": "1000"})["ticket_min_minor"]  # not coerced from a string


def test_onbd_t22_preferences_changed_event() -> None:
    user = investor()
    client = api(user)
    client.patch(PROFILE, INVESTOR_PREFS, format="json")
    changed = events_of("profile.preferences_changed")
    assert len(changed) == 1 and sorted(changed[0]["changed_fields"]) == sorted(INVESTOR_PREFS)
    assert len(events_of("profile.updated")) == 1  # same transaction, same request
    client.patch(PROFILE, INVESTOR_PREFS, format="json")
    client.patch(PROFILE, {"industries": ["saas", "fintech"]}, format="json")  # reordered equal list
    assert len(events_of("profile.preferences_changed")) == 1
    client.patch(PROFILE, {"risk_appetite": "high", "background": "New text"}, format="json")
    assert events_of("profile.preferences_changed")[-1]["changed_fields"] == ["risk_appetite"]
    before = len(events_of("profile.preferences_changed"))
    client.patch(PROFILE, {"background": "Only background changed"}, format="json")
    assert len(events_of("profile.preferences_changed")) == before
    for role in (Role.FOUNDER, Role.ENGINEER):
        api(user_in(role=role)).patch(PROFILE, {"headline": "Anything"}, format="json")
    assert len(events_of("profile.preferences_changed")) == before  # never for founders and engineers


def test_onbd_t23_get_investor_preferences_and_endpoint(django_assert_num_queries) -> None:
    user = investor()
    assert profiles.get_investor_preferences(user) is None  # nothing set
    client = api(user)
    client.patch(PROFILE, INVESTOR_PREFS, format="json")
    prefs = profiles.get_investor_preferences(user)
    assert dataclasses.is_dataclass(prefs) and prefs.industries == ("fintech", "saas") and prefs.stages == ("mvp",)
    with pytest.raises(dataclasses.FrozenInstanceError):
        prefs.currency = "EUR"
    with django_assert_num_queries(1):
        profiles.get_investor_preferences(user)
    body = client.get(PREFS).json()
    assert body["industries"] == ["fintech", "saas"] and body["currency"] == "USD"
    assert code(api(user_in()).get(PREFS)) == "forbidden_role"
    assert api(user_in()).get(PREFS).status_code == 403
    sentence = profiles.preferences_context(user)
    assert sentence.startswith("Stated interests: fintech, saas")
    for word in ("recommend", "should invest", "best for you", "we suggest", "must invest"):
        assert word not in sentence.lower()
    assert profiles.get_investor_preferences(user_in()) is None  # founders have none
