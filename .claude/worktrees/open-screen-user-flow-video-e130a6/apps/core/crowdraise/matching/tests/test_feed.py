# mypy: ignore-errors
"""MATCH-F04 tests: ranked discovery feed (MATCH-T39 .. MATCH-T49)."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from crowdraise.matching import services, tasks
from crowdraise.matching.constants import MATCH_DISCLAIMER
from crowdraise.matching.models import MatchScore
from crowdraise.matching.scoring import InvestorPrefs, StartupFacts, score
from crowdraise.onboarding.models import AccreditationCheck
from crowdraise.startups.models import ModerationState, StartupStatus

from .conftest import assert_no_forbidden_wording, collect_strings


@pytest.mark.django_db
def test_match_t39_t40_feed_ordering_and_hand_calculated_score(investor, startup, api):
    inv = investor()
    now = timezone.now()
    s_new_90 = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000, published_at=now)
    s_old_90 = startup(
        industry="fintech", stage="mvp", funding_ask_minor=10_000_000, published_at=now - timedelta(hours=1)
    )
    s_60 = startup(industry="fintech", stage="growth", funding_ask_minor=50_000_000, published_at=now)
    s_50 = startup(industry="gaming", stage="growth", funding_ask_minor=10_000_000, published_at=now)

    r = api(inv).get("/api/v1/matching/feed")
    assert r.status_code == 200
    cards = r.json()["results"]
    assert [c["startup_id"] for c in cards] == [str(s_new_90.pk), str(s_old_90.pk), str(s_60.pk), str(s_50.pk)]
    assert [c["score"] for c in cards] == [90, 90, 45, 35]

    # Hand-calculated score equals card score and match_pct
    prefs = InvestorPrefs(("fintech", "saas"), ("mvp", "early_revenue"), 2_500_000, 25_000_000, "USD", "medium")
    for card, st_obj in zip(cards, [s_new_90, s_old_90, s_60, s_50], strict=True):
        expected = score(prefs, StartupFacts.from_startup(st_obj)).score
        assert card["score"] == expected
        assert card["match_pct"] == expected


@pytest.mark.django_db
def test_match_t41_non_discoverable_statuses_excluded(investor, startup, api):
    inv = investor()
    s_ok = startup()
    startup(status=StartupStatus.DRAFT)
    startup(status=StartupStatus.READY)
    startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.HIDDEN)
    startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.REMOVED)
    startup(status=StartupStatus.FUNDED)
    startup(status=StartupStatus.CLOSED)

    cards = api(inv).get("/api/v1/matching/feed").json()["results"]
    assert [c["startup_id"] for c in cards] == [str(s_ok.pk)]


@pytest.mark.django_db
def test_match_t42_unscored_startup_scored_on_read(investor, startup, api):
    inv = investor()
    s = startup()
    assert not MatchScore.objects.filter(investor=inv, startup=s).exists()

    cards = api(inv).get("/api/v1/matching/feed").json()["results"]
    assert [c["startup_id"] for c in cards] == [str(s.pk)]
    assert MatchScore.objects.filter(investor=inv, startup=s).exists()


@pytest.mark.django_db
def test_match_t43_feed_pagination_and_validation(investor, startup, api):
    inv = investor()
    for _ in range(25):
        startup()

    client = api(inv)
    seen: list[str] = []
    cursor = None
    sizes: list[int] = []
    while True:
        params = {"limit": 10}
        if cursor:
            params["cursor"] = cursor
        res = client.get("/api/v1/matching/feed", params)
        assert res.status_code == 200
        data = res.json()
        sizes.append(len(data["results"]))
        seen.extend(c["startup_id"] for c in data["results"])
        cursor = data["next_cursor"]
        if cursor is None:
            break

    assert sizes == [10, 10, 5]
    assert len(seen) == 25
    assert len(set(seen)) == 25

    for bad_limit in (0, 101, "abc"):
        r_lim = client.get("/api/v1/matching/feed", {"limit": bad_limit})
        assert r_lim.status_code == 400
        assert r_lim.json()["error"]["code"] == "validation_error"

    r_cur = client.get("/api/v1/matching/feed", {"cursor": "garbage"})
    assert r_cur.status_code == 400
    assert r_cur.json()["error"]["code"] == "invalid_cursor"


@pytest.mark.django_db
def test_match_t44_engagement_filtering_and_error_resilience(investor, startup, api, engagement):
    inv = investor()
    startups = [startup() for _ in range(6)]
    client = api(inv)

    # Default: all 6 returned
    assert len(client.get("/api/v1/matching/feed").json()["results"]) == 6

    state_map = {startups[0].pk: "contracted", startups[1].pk: "abandoned"}
    with engagement(state_map):
        r_ex = client.get("/api/v1/matching/feed", {"limit": 3, "exclude_engaged": "true"}).json()
        assert len(r_ex["results"]) == 3
        returned_ids = {c["startup_id"] for c in r_ex["results"]}
        assert str(startups[0].pk) not in returned_ids
        assert str(startups[1].pk) not in returned_ids

        r_inc = client.get("/api/v1/matching/feed", {"exclude_engaged": "false"}).json()
        assert len(r_inc["results"]) == 6

    def boom(_inv, _ids):
        raise RuntimeError("provider down")

    with engagement(boom):
        r_err = client.get("/api/v1/matching/feed").json()
        assert len(r_err["results"]) == 6


@pytest.mark.django_db
def test_match_t45_t46_t48_incomplete_profile_meta_and_card_shape(investor, startup, api):
    inv = investor(None)
    s_poc = startup(live_demo_url="https://poc.crowdraise.app/demo")
    s_no_poc = startup(live_demo_url=None)

    res = api(inv).get("/api/v1/matching/feed")
    assert res.status_code == 200
    body = res.json()

    meta = body["meta"]
    assert meta["disclaimer"] == MATCH_DISCLAIMER
    assert meta["advisory_scope"] == "information_only"
    assert meta["ai_generated"] is False
    assert meta["profile_complete"] is False
    assert isinstance(meta["profile_completeness_pct"], int)

    for text in collect_strings(body):
        assert_no_forbidden_wording(text)

    expected_keys = {
        "startup_id",
        "name",
        "tagline",
        "industry",
        "stage",
        "funding_ask_minor",
        "currency",
        "equity_offered_pct",
        "score",
        "match_pct",
        "has_live_poc",
        "published_at",
        "founder",
    }
    by_id = {c["startup_id"]: c for c in body["results"]}
    assert set(by_id[str(s_poc.pk)].keys()) == expected_keys
    assert by_id[str(s_poc.pk)]["has_live_poc"] is True
    assert by_id[str(s_no_poc.pk)]["has_live_poc"] is False
    assert by_id[str(s_poc.pk)]["score"] == 50


@pytest.mark.django_db
def test_match_t47_accreditation_statuses_never_block(investor, startup, api):
    inv = investor()
    startup()
    client = api(inv)

    assert client.get("/api/v1/matching/feed").json()["meta"]["accreditation_status"] == "none"

    check = AccreditationCheck.objects.create(
        investor=inv,
        method="self_cert",
        status=AccreditationCheck.Status.PENDING,
        started_at=timezone.now(),
    )
    assert client.get("/api/v1/matching/feed").json()["meta"]["accreditation_status"] == "pending"

    check.status = AccreditationCheck.Status.VERIFIED
    check.expires_at = timezone.now() + timedelta(days=30)
    check.save()
    assert client.get("/api/v1/matching/feed").json()["meta"]["accreditation_status"] == "verified"

    check.expires_at = timezone.now() - timedelta(days=1)
    check.save()
    assert client.get("/api/v1/matching/feed").json()["meta"]["accreditation_status"] == "expired"


@pytest.mark.django_db
def test_match_t49_query_count_and_refreshing_flag(investor, startup, api, django_assert_max_num_queries, settings):
    inv = investor()
    for _ in range(20):
        startup()
    services.recompute_for_investor(inv.pk)

    client = api(inv)
    with django_assert_max_num_queries(13):
        r = client.get("/api/v1/matching/feed", {"limit": 20})
        assert r.status_code == 200
        assert len(r.json()["results"]) == 20

    # Stale scores above inline max -> scores_refreshing=True
    inv.investorprofile.risk_appetite = "high"
    inv.investorprofile.save()
    settings.MATCH_INLINE_RECOMPUTE_MAX = 5
    with patch.object(tasks.recompute_investor, "delay") as spy_delay:
        r_ref = client.get("/api/v1/matching/feed")
        assert r_ref.status_code == 200
        assert r_ref.json()["meta"]["scores_refreshing"] is True
        spy_delay.assert_called_once()
