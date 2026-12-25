# mypy: ignore-errors
"""MATCH cross-cutting tests (MATCH-T62 .. MATCH-T68)."""

from io import StringIO

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, UserStatus
from crowdraise.matching.constants import MATCH_DISCLAIMER
from crowdraise.matching.scoring import InvestorPrefs, StartupFacts, score

from .conftest import assert_no_forbidden_wording, collect_strings
from .factories import make_user


@pytest.mark.django_db
def test_match_t62_authorization_matrix(investor, founder, engineer, admin, startup, api):
    inv_inactive = make_user(Role.INVESTOR, status=UserStatus.PENDING_VERIFICATION)
    s = startup()
    endpoints = [
        "/api/v1/matching/preferences",
        "/api/v1/matching/feed",
        "/api/v1/matching/search",
        f"/api/v1/matching/startups/{s.pk}/score",
    ]
    for url in endpoints:
        r_anon = api(None).get(url)
        assert r_anon.status_code == 401
        assert r_anon.json()["error"]["code"] == "unauthenticated"

        r_inact = api(inv_inactive).get(url)
        assert r_inact.status_code == 403
        assert r_inact.json()["error"]["code"] == "account_not_active"

        for u in (founder, engineer, admin):
            r_role = api(u).get(url)
            assert r_role.status_code == 403
            assert r_role.json()["error"]["code"] == "forbidden_role"


@pytest.mark.django_db
def test_match_t63_non_accredited_investor_discovers_freely(investor, startup, api):
    inv = investor()
    s = startup()
    client = api(inv)
    for url in (
        "/api/v1/matching/preferences",
        "/api/v1/matching/feed",
        "/api/v1/matching/search",
        f"/api/v1/matching/startups/{s.pk}/score",
    ):
        r = client.get(url)
        assert r.status_code == 200
        assert r.json().get("error", {}).get("code") != "accreditation_required"


def test_match_t64_us_only_eur_startup_neutral_range():
    prefs = InvestorPrefs(("fintech",), ("mvp",), 1_000_000, 10_000_000, "USD", "high")
    eur_startup = StartupFacts("fintech", "mvp", 5_000_000, "EUR")
    res = score(prefs, eur_startup)
    assert "range" in res.neutral_factors
    assert res.score == 88  # 35 + 20 + 12.5 + 20 = 87.5 -> 88


@pytest.mark.django_db
def test_match_t65_li11_sweep_responses(investor, startup, api):
    inv = investor()
    s = startup()
    client = api(inv)
    for url in ("/api/v1/matching/feed", "/api/v1/matching/search"):
        body = client.get(url).json()
        assert body["meta"]["disclaimer"] == MATCH_DISCLAIMER
        for text in collect_strings(body):
            assert_no_forbidden_wording(text)

    detail = client.get(f"/api/v1/matching/startups/{s.pk}/score").json()
    assert detail["disclaimer"] == MATCH_DISCLAIMER
    for text in collect_strings(detail):
        assert_no_forbidden_wording(text)


@pytest.mark.django_db
def test_match_t66_openapi_schema_includes_all_matching_operations():
    c = APIClient(HTTP_HOST="localhost")
    r = c.get("/api/v1/schema?format=json")
    assert r.status_code == 200
    paths = r.json()["paths"]
    assert "/api/v1/matching/preferences" in paths
    assert "get" in paths["/api/v1/matching/preferences"]
    assert "put" in paths["/api/v1/matching/preferences"]
    assert "/api/v1/matching/feed" in paths
    assert "/api/v1/matching/search" in paths
    assert "/api/v1/matching/startups/{startup_id}/score" in paths


@pytest.mark.django_db
def test_match_t67_throttle_on_feed(investor, startup, api, settings):
    inv = investor()
    startup()
    client = api(inv)
    settings.THROTTLE_GLOBAL = "2/min"
    assert client.get("/api/v1/matching/feed").status_code == 200
    assert client.get("/api/v1/matching/feed").status_code == 200
    r3 = client.get("/api/v1/matching/feed")
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "rate_limited"


@pytest.mark.django_db
def test_match_t68_migrations_clean():
    out = StringIO()
    call_command("makemigrations", "matching", check=True, dry_run=True, stdout=out)
