# mypy: ignore-errors
"""DASH-F05 checks: health boundaries, access, freshness, live hint."""

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.contracts.models import Contract
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.integrations import health, progress, sync
from crowdraise.integrations.mcp import default_snapshot
from crowdraise.integrations.models import Integration
from crowdraise.integrations.tests.test_connections import _connected, _mcp

pytestmark = pytest.mark.django_db(transaction=True)
NOW = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)


def _metrics(done, velocity=()):
    return {
        "sprint_start": "2026-12-01T00:00:00Z",
        "sprint_end": "2026-12-15T00:00:00Z",  # NOW is exactly 50% through
        "sprint_completion_pct": done,
        "velocity": [{"sprint": f"S{i}", "points": p} for i, p in enumerate(velocity)],
    }


@pytest.mark.parametrize(
    ("done", "expected"),
    [(50, "on_track"), (40, "on_track"), (39.9, "at_risk"), (25, "at_risk"), (24.9, "off_track"), (0, "off_track")],
)
def test_dash_f05_indicator_boundaries(done, expected):
    assert health.indicator(_metrics(done), NOW, NOW) == expected


def test_dash_f05_indicator_velocity_downgrade_and_unknown():
    assert health.indicator(_metrics(50, [20, 20, 20, 14.1]), NOW, NOW) == "on_track"
    assert health.indicator(_metrics(50, [20, 20, 20, 13.9]), NOW, NOW) == "at_risk"
    assert health.indicator(_metrics(30, [20, 20, 20, 1]), NOW, NOW) == "off_track"
    assert health.indicator(_metrics(50, [20, 20, 1]), NOW, NOW) == "on_track"  # fewer than 4 sprints
    assert health.indicator(_metrics(50), NOW - timedelta(hours=25), NOW) == "unknown"
    assert health.indicator({**_metrics(50), "sprint_end": None}, NOW, NOW) == "unknown"
    assert health.indicator(None, NOW, NOW) == "unknown"


def test_dash_f05_progress_access_freshness_and_indicator_hook():
    founder, startup, row = _connected()
    sync.run(row.pk, "manual")
    body = client_for(founder).get(f"{API}/startups/{startup.pk}/progress").json()
    assert body["jira"]["sprint_name"] == "Sprint 4" and body["jira"]["completion_pct"] == "40.0"
    assert (
        body["notion"] is None
        and body["stale"] is False
        and body["connections"] == {"jira": "connected", "notion": None}
    )
    assert "enc_access_token" not in str(body) and str(row.pk) not in str(body)
    # strangers and unrelated investors get 404, engineers too
    for role in (Role.INVESTOR, Role.ENGINEER, Role.FOUNDER):
        assert client_for(UserFactory(role=role)).get(f"{API}/startups/{startup.pk}/progress").status_code == 404
    # an investor with a live contract gains access; completed contracts do not count
    deal = agreed_deal(founder=founder)
    contract = Contract.objects.create(
        deal=deal,
        summary_version=1,
        title="t",
        terms_snapshot={},
        currency="USD",
        funding_mode="lump_sum",
        founder=founder,
        investor=deal.investor,
        startup=deal.startup,
    )
    assert client_for(deal.investor).get(f"{API}/startups/{deal.startup_id}/progress").status_code == 200
    Contract.objects.filter(pk=contract.pk).update(status="COMPLETED")
    assert client_for(deal.investor).get(f"{API}/startups/{deal.startup_id}/progress").status_code == 200  # open deal
    # staleness: old snapshot or disconnected integration
    from crowdraise.integrations.models import ProgressSnapshot

    ProgressSnapshot.objects.update(fetched_at=timezone.now() - timedelta(minutes=31))
    assert client_for(founder).get(f"{API}/startups/{startup.pk}/progress").json()["stale"] is True
    assert health.indicator_for_startups([startup.pk])[startup.pk] in ("on_track", "at_risk", "off_track")


def test_dash_f05_live_hint_ticker_and_channel_authorizer(monkeypatch):
    from crowdraise.integrations import tasks

    founder, startup, row = _connected()
    client = client_for(founder)
    assert client.get(f"{API}/startups/{startup.pk}/progress/live").json() == {"ok": True, "expires_in": 300}
    queued = []
    monkeypatch.setattr(tasks.sync_one, "delay", lambda *a: queued.append(a))
    from django.core.cache import cache

    cache.delete(f"integ:live:{row.pk}")
    assert progress.live_tick() == 1 and queued[0][1] == "live"
    assert progress.live_tick() == 0  # once per 60 s per integration
    assert progress.authorize_channel(founder.pk, f"progress:{startup.pk}") is True
    assert progress.authorize_channel(UserFactory(role=Role.INVESTOR).pk, f"progress:{startup.pk}") is False
    assert progress.authorize_channel(founder.pk, "progress:nope") is False
    progress._redis().zrem(progress.INTEREST_KEY, str(startup.pk))
    assert Integration.objects.count() == 1 and _mcp() is not None and default_snapshot("jira")
