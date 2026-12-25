# mypy: ignore-errors
"""MATCH-F05 tests: search, filters, and sort (MATCH-T50 .. MATCH-T57)."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from crowdraise.matching import search_docs
from crowdraise.matching.models import StartupSearchDoc
from crowdraise.startups.models import ModerationState, StartupStatus


@pytest.mark.django_db
def test_match_t50_text_search_and_injection_safety(investor, startup, api):
    inv = investor()
    s1 = startup(name="PayGrid", tagline="Instant treasury rails", industry="fintech")
    s2 = startup(name="BioLab", tagline="Genomics diagnostics", industry="healthtech")
    s3 = startup(name="NeuralCore", tagline="Deep learning ops", industry="ai_ml")
    search_docs.rebuild_all()

    client = api(inv)
    assert [c["startup_id"] for c in client.get("/api/v1/matching/search", {"q": "PayGrid"}).json()["results"]] == [
        str(s1.pk)
    ]
    assert [c["startup_id"] for c in client.get("/api/v1/matching/search", {"q": "diagnostics"}).json()["results"]] == [
        str(s2.pk)
    ]
    assert [
        c["startup_id"]
        for c in client.get("/api/v1/matching/search", {"q": "artificial intelligence"}).json()["results"]
    ] == [str(s3.pk)]
    assert len(client.get("/api/v1/matching/search", {"q": "PayGrid OR BioLab -Genomics"}).json()["results"]) == 1

    # 100 chars ok, 101 chars 400
    assert client.get("/api/v1/matching/search", {"q": "a" * 100}).status_code == 200
    r101 = client.get("/api/v1/matching/search", {"q": "a" * 101})
    assert r101.status_code == 400
    assert "q" in r101.json()["error"]["details"]["fields"]

    # SQL injection harmless
    r_inj = client.get("/api/v1/matching/search", {"q": "'; DROP TABLE startups_startup; --"})
    assert r_inj.status_code == 200


@pytest.mark.django_db
def test_match_t51_filters_and_combinations(investor, startup, api):
    inv = investor()
    s1 = startup(
        industry="fintech",
        stage="mvp",
        funding_ask_minor=10_000_000,
        equity_offered_pct=Decimal("10.00"),
        live_demo_url="https://poc.crowdraise.app/1",
    )
    s2 = startup(
        industry="saas",
        stage="early_revenue",
        funding_ask_minor=20_000_000,
        equity_offered_pct=Decimal("15.00"),
        live_demo_url=None,
    )
    s3 = startup(
        industry="gaming",
        stage="growth",
        funding_ask_minor=50_000_000,
        equity_offered_pct=Decimal("25.00"),
        live_demo_url=None,
    )
    client = api(inv)

    # Repeated and comma-separated industry
    r_rep = client.get("/api/v1/matching/search?industry=fintech&industry=saas").json()
    assert {c["startup_id"] for c in r_rep["results"]} == {str(s1.pk), str(s2.pk)}
    r_com = client.get("/api/v1/matching/search?industry=fintech,saas").json()
    assert {c["startup_id"] for c in r_com["results"]} == {str(s1.pk), str(s2.pk)}

    # Combined filters
    r_combo = client.get(
        "/api/v1/matching/search",
        {
            "industry": "fintech,saas",
            "stage": "mvp",
            "ask_min": 5_000_000,
            "ask_max": 15_000_000,
            "equity_min": "5",
            "equity_max": "12",
            "min_match": 80,
            "has_poc": "true",
        },
    ).json()
    assert [c["startup_id"] for c in r_combo["results"]] == [str(s1.pk)]
    assert r_combo["total_estimate"] == 1
    assert str(s3.pk) not in {c["startup_id"] for c in r_combo["results"]}


@pytest.mark.django_db
def test_match_t52_filter_validation(investor, api):
    inv = investor()
    client = api(inv)

    r_ask = client.get("/api/v1/matching/search", {"ask_min": 500, "ask_max": 100})
    assert r_ask.status_code == 400
    assert {"ask_min", "ask_max"}.issubset(r_ask.json()["error"]["details"]["fields"])

    r_eq = client.get("/api/v1/matching/search", {"equity_min": 50, "equity_max": 10})
    assert r_eq.status_code == 400
    assert {"equity_min", "equity_max"}.issubset(r_eq.json()["error"]["details"]["fields"])

    for params, field in [
        ({"min_match": 101}, "min_match"),
        ({"ask_min": -1}, "ask_min"),
        ({"equity_max": 101}, "equity_max"),
        ({"industry": "nope"}, "industry"),
    ]:
        r = client.get("/api/v1/matching/search", params)
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "validation_error"
        assert field in r.json()["error"]["details"]["fields"]


@pytest.mark.django_db
def test_match_t53_t54_sorts_pagination_and_cursor_mismatch(investor, startup, api):
    inv = investor()
    now = timezone.now()
    s_a = startup(funding_ask_minor=5_000_000, published_at=now - timedelta(hours=3))
    s_b = startup(funding_ask_minor=20_000_000, published_at=now - timedelta(hours=1))
    s_c = startup(funding_ask_minor=None, published_at=now - timedelta(hours=2))
    s_d = startup(funding_ask_minor=10_000_000, published_at=now)
    client = api(inv)

    # sort=newest
    newest_ids = []
    cur = None
    while True:
        p = {"sort": "newest", "limit": 2}
        if cur:
            p["cursor"] = cur
        d = client.get("/api/v1/matching/search", p).json()
        newest_ids.extend(c["startup_id"] for c in d["results"])
        cur = d["next_cursor"]
        if not cur:
            break
    assert newest_ids == [str(s_d.pk), str(s_b.pk), str(s_c.pk), str(s_a.pk)]

    # sort=ask (nulls last)
    ask_ids = []
    cur = None
    while True:
        p = {"sort": "ask", "limit": 2}
        if cur:
            p["cursor"] = cur
        d = client.get("/api/v1/matching/search", p).json()
        ask_ids.extend(c["startup_id"] for c in d["results"])
        cur = d["next_cursor"]
        if not cur:
            break
    assert ask_ids == [str(s_a.pk), str(s_d.pk), str(s_b.pk), str(s_c.pk)]

    # Cursor from sort=newest rejected on sort=ask
    first_page = client.get("/api/v1/matching/search", {"sort": "newest", "limit": 2}).json()
    r_mismatch = client.get("/api/v1/matching/search", {"sort": "ask", "cursor": first_page["next_cursor"]})
    assert r_mismatch.status_code == 400
    assert r_mismatch.json()["error"]["code"] == "invalid_cursor"


@pytest.mark.django_db
def test_match_t55_total_estimate_exact_and_capped(investor, startup, api):
    inv = investor()
    for _ in range(5):
        startup()
    client = api(inv)
    r5 = client.get("/api/v1/matching/search").json()
    assert r5["total_estimate"] == 5
    assert r5["meta"]["total_is_capped"] is False

    # Bulk create 1,200 more startups directly for speed
    from crowdraise.startups.models import Startup

    owner = Startup.objects.first().owner
    now = timezone.now()
    Startup.objects.bulk_create(
        [
            Startup(
                owner=owner,
                name=f"Bulk {i}",
                slug=f"bulk-cap-{i}",
                industry="fintech",
                stage="mvp",
                status=StartupStatus.PUBLISHED,
                moderation_state=ModerationState.VISIBLE,
                published_at=now,
            )
            for i in range(1200)
        ]
    )
    r_cap = client.get("/api/v1/matching/search").json()
    assert r_cap["total_estimate"] == 1000
    assert r_cap["meta"]["total_is_capped"] is True


@pytest.mark.django_db
def test_match_t56_search_docs_sync_and_rebuild(investor, startup, api):
    inv = investor()
    s = startup(name="AlphaVault")
    assert search_docs.sync(s.pk) is True
    assert search_docs.sync(s.pk) is False  # unchanged source_hash

    s.name = "OmegaVault"
    s.save()
    out = StringIO()
    call_command("rebuild_search_docs", stdout=out)
    assert "synced=1" in out.getvalue()
    assert StartupSearchDoc.objects.filter(startup=s).exists()

    res = api(inv).get("/api/v1/matching/search", {"q": "OmegaVault"}).json()
    assert [c["startup_id"] for c in res["results"]] == [str(s.pk)]


@pytest.mark.django_db
def test_match_t57_search_excludes_draft_hidden_and_engaged(investor, startup, api, engagement):
    inv = investor()
    s_ok = startup(name="VisibleCo")
    s_eng = startup(name="EngagedCo")
    startup(name="DraftCo", status=StartupStatus.DRAFT)
    startup(name="HiddenCo", status=StartupStatus.PUBLISHED, moderation_state=ModerationState.HIDDEN)

    client = api(inv)
    with engagement({s_eng.pk: "contracted"}):
        r = client.get("/api/v1/matching/search").json()
        assert [c["startup_id"] for c in r["results"]] == [str(s_ok.pk)]
