# mypy: ignore-errors
"""Full-pipeline checks for MATCH module (P01 .. P09)."""

import time
from datetime import timedelta

import pytest
from django.contrib.postgres.search import SearchQuery
from django.db import transaction
from django.utils import timezone

from config.celery import app as celery_app
from crowdraise import events
from crowdraise.audit.pii import assert_no_pii
from crowdraise.events.models import OutboxEvent
from crowdraise.matching import search_docs
from crowdraise.matching.constants import MATCH_DISCLAIMER
from crowdraise.matching.models import MatchScore, StartupSearchDoc
from crowdraise.matching.scoring import InvestorPrefs, StartupFacts, score
from crowdraise.startups.models import ModerationState, Startup, StartupStatus

from .conftest import assert_no_forbidden_wording, collect_strings


@pytest.fixture
def eager_celery():
    old = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    try:
        yield
    finally:
        celery_app.conf.task_always_eager = old


@pytest.mark.django_db(transaction=True)
def test_pipeline_p01_publish_to_feed_detail_and_notification(
    investor, startup, api, drain, eager_celery, notifications_for, fake_email
):
    inv = investor({"risk_appetite": "high"})
    s = startup(name="PayFlow", industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    before_emails = len(fake_email.calls)

    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()

    client = api(inv)
    feed_body = client.get("/api/v1/matching/feed").json()
    assert feed_body["results"][0]["startup_id"] == str(s.pk)
    feed_score = feed_body["results"][0]["score"]
    assert feed_body["meta"]["disclaimer"] == MATCH_DISCLAIMER

    detail_body = client.get(f"/api/v1/matching/startups/{s.pk}/score").json()
    assert detail_body["score"] == feed_score == 100
    assert detail_body["disclaimer"] == MATCH_DISCLAIMER

    notifs = notifications_for(inv)
    assert len(notifs) == 1
    assert notifs[0].type == "match.high"
    assert MATCH_DISCLAIMER in notifs[0].body
    assert str(feed_score) in notifs[0].body
    assert len(fake_email.calls) == before_emails + 1


@pytest.mark.django_db(transaction=True)
def test_pipeline_p02_preferences_via_matching_and_onboarding(
    investor, startup, api, drain, eager_celery, notifications_for
):
    inv = investor({"industries": ["fintech"], "stages": ["mvp"], "risk_appetite": "high"})
    s_fin = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    s_game = startup(industry="gaming", stage="growth", funding_ask_minor=10_000_000)
    client = api(inv)

    first_order = [c["startup_id"] for c in client.get("/api/v1/matching/feed").json()["results"]]
    assert first_order[0] == str(s_fin.pk)

    # Change via PUT /matching/preferences
    r1 = client.put(
        "/api/v1/matching/preferences",
        {
            "industries": ["gaming"],
            "stages": ["growth"],
            "ticket_min_minor": 2_500_000,
            "ticket_max_minor": 25_000_000,
            "currency": "USD",
            "risk_appetite": "low",
        },
        format="json",
    )
    assert r1.status_code == 200
    drain()
    second_order = [c["startup_id"] for c in client.get("/api/v1/matching/feed").json()["results"]]
    assert second_order[0] == str(s_game.pk)

    # Change back via PATCH /onboarding/profile
    r2 = client.patch(
        "/api/v1/onboarding/profile",
        {"industries": ["fintech"], "stages": ["mvp"], "risk_appetite": "high"},
        format="json",
    )
    assert r2.status_code == 200
    drain()
    third_order = [c["startup_id"] for c in client.get("/api/v1/matching/feed").json()["results"]]
    assert third_order[0] == str(s_fin.pk)
    assert OutboxEvent.objects.filter(type="profile.preferences_changed").count() == 2
    assert notifications_for(inv) == []


@pytest.mark.django_db(transaction=True)
def test_pipeline_p03_startup_edit_recomputes_and_dedupes_notifications(
    investor, startup, drain, eager_celery, notifications_for
):
    inv = investor(
        {
            "industries": ["fintech"],
            "stages": ["mvp"],
            "ticket_min_minor": 5_000_000,
            "ticket_max_minor": 15_000_000,
            "risk_appetite": "high",
        }
    )
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=50_000_000)

    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()
    assert MatchScore.objects.get(investor=inv, startup=s).score == 75
    assert [n.type for n in notifications_for(inv)] == ["startup.published"]

    s.funding_ask_minor = 10_000_000
    s.save()
    with transaction.atomic():
        events.emit("context.versioned", {"startup_id": str(s.pk), "version": 2})
    drain()
    assert MatchScore.objects.get(investor=inv, startup=s).score == 100
    assert [n.type for n in notifications_for(inv)] == ["startup.published", "match.high"]


@pytest.mark.django_db(transaction=True)
def test_pipeline_p04_moderation_hide_and_restore(investor, startup, api, drain, eager_celery, notifications_for):
    inv = investor({"risk_appetite": "high"})
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()
    client = api(inv)
    assert len(notifications_for(inv)) == 1

    s.moderation_state = ModerationState.HIDDEN
    s.save()
    assert client.get("/api/v1/matching/feed").json()["results"] == []
    assert client.get("/api/v1/matching/search").json()["results"] == []
    assert client.get(f"/api/v1/matching/startups/{s.pk}/score").status_code == 404

    s.moderation_state = ModerationState.VISIBLE
    s.save()
    feed_res = client.get("/api/v1/matching/feed").json()["results"]
    assert len(feed_res) == 1 and feed_res[0]["score"] == 100
    assert len(notifications_for(inv)) == 1


@pytest.mark.django_db
def test_pipeline_p05_engagement_provider_across_feed_and_search(investor, startup, api, engagement):
    inv = investor()
    s1 = startup(name="KeepCo")
    s2 = startup(name="ContractedCo")
    client = api(inv)

    with engagement({s2.pk: "contracted"}):
        assert [c["startup_id"] for c in client.get("/api/v1/matching/feed").json()["results"]] == [str(s1.pk)]
        assert [c["startup_id"] for c in client.get("/api/v1/matching/search").json()["results"]] == [str(s1.pk)]
        assert len(client.get("/api/v1/matching/feed", {"exclude_engaged": "false"}).json()["results"]) == 2
        assert len(client.get("/api/v1/matching/search", {"exclude_engaged": "false"}).json()["results"]) == 2


@pytest.mark.django_db
def test_pipeline_p06_scale_2000_startups_and_index_explain(investor, founder, api):
    inv = investor()
    now = timezone.now()
    Startup.objects.bulk_create(
        [
            Startup(
                owner=founder,
                name=f"ScaleCo {i}",
                slug=f"scale-co-{i}",
                industry="fintech" if i % 2 == 0 else "gaming",
                stage="mvp",
                status=StartupStatus.PUBLISHED,
                moderation_state=ModerationState.VISIBLE,
                funding_ask_minor=10_000_000,
                published_at=now - timedelta(seconds=i),
            )
            for i in range(2000)
        ]
    )
    client = api(inv)

    t0 = time.monotonic()
    r_cold = client.get("/api/v1/matching/feed", {"limit": 20})
    cold_ms = (time.monotonic() - t0) * 1000
    assert r_cold.status_code == 200
    assert len(r_cold.json()["results"]) == 20
    assert cold_ms < 5000

    t1 = time.monotonic()
    r_warm = client.get("/api/v1/matching/feed", {"limit": 20})
    warm_ms = (time.monotonic() - t1) * 1000
    assert r_warm.status_code == 200
    assert warm_ms < 300

    # Verify index plan on MatchScore
    explain_feed = (
        MatchScore.objects.select_related("startup")
        .filter(
            investor=inv, startup__status=StartupStatus.PUBLISHED, startup__moderation_state=ModerationState.VISIBLE
        )
        .order_by("-score", "-startup__published_at", "-startup_id")[:20]
        .explain()
    )
    assert "matching_inv_score_idx" in explain_feed or "Index" in explain_feed

    # Populate docs and verify search
    search_docs.rebuild_all()
    q = SearchQuery("ScaleCo", config="english", search_type="websearch")
    explain_search = StartupSearchDoc.objects.filter(search_vector=q).explain()
    assert "SearchDoc" in explain_search or "matching_startupsearchdoc" in explain_search


@pytest.mark.django_db(transaction=True)
def test_pipeline_p07_p08_p09_rules_privacy_and_openapi(investor, startup, api, drain, eager_celery, json_logs):
    inv = investor({"industries": ["cleantech"]})
    s = startup(industry="cleantech", currency="EUR")
    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()

    # EUR startup neutral on range
    prefs = InvestorPrefs(("cleantech",), ("mvp",), 1_000_000, 10_000_000, "USD", "medium")
    res = score(prefs, StartupFacts.from_startup(s))
    assert "range" in res.neutral_factors

    client = api(inv)
    for url in ("/api/v1/matching/feed", "/api/v1/matching/search", f"/api/v1/matching/startups/{s.pk}/score"):
        r = client.get(url)
        assert r.status_code == 200
        body = r.json()
        for text in collect_strings(body):
            assert_no_forbidden_wording(text)

    for line in json_logs:
        if str(line.get("event", "")).startswith("matching."):
            assert "cleantech" not in str(line)
            assert_no_pii(line)

    schema = client.get("/api/v1/schema?format=json").json()
    for p in (
        "/api/v1/matching/preferences",
        "/api/v1/matching/feed",
        "/api/v1/matching/search",
        "/api/v1/matching/startups/{startup_id}/score",
    ):
        assert p in schema["paths"]
