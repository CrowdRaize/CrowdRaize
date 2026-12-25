# mypy: ignore-errors
"""DASH-F03 checks with the fake workspace provider."""

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.utils import timezone

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.contracts.tests.helpers import API, client_for
from crowdraise.integrations import tokens
from crowdraise.integrations.models import Integration, OAuthState
from crowdraise.platform import providers
from crowdraise.startups.models import Startup

pytestmark = pytest.mark.django_db(transaction=True)


def _setup():
    founder = UserFactory(role=Role.FOUNDER)
    startup = Startup.objects.create(
        owner=founder, name="Acme", slug=f"a-{founder.pk.hex[:8]}", industry="saas", stage="seed"
    )
    return founder, startup


def _connect(founder, startup, provider="jira", code="ok"):
    client = client_for(founder)
    res = client.post(
        f"{API}/integrations/oauth/start", {"provider": provider, "startup_id": str(startup.pk)}, format="json"
    )
    assert res.status_code == 200, res.content
    state = parse_qs(urlparse(res.json()["authorize_url"]).query)["state"][0]
    return client, client.get(f"{API}/integrations/oauth/callback", {"code": code, "state": state}), state


def test_dash_f03_connect_list_select_disconnect():
    founder, startup = _setup()
    client, cb, state = _connect(founder, startup)
    assert cb.status_code == 302 and "status=connected" in cb["Location"] and cb["Cache-Control"] == "no-store"
    row = Integration.objects.get(startup=startup)
    assert row.status == "connected" and row.enc_access_token.startswith("fake-access") and row.token_expires_at
    # state is single use
    again = client.get(f"{API}/integrations/oauth/callback", {"code": "ok", "state": state})
    assert "invalid_state" in again["Location"]
    # second start is refused while connected
    assert (
        client.post(
            f"{API}/integrations/oauth/start", {"provider": "jira", "startup_id": str(startup.pk)}, format="json"
        ).status_code
        == 409
    )
    listing = client.get(f"{API}/integrations/connections", {"startup_id": str(startup.pk)}).json()
    assert listing["next_cursor"] is None and "enc_access_token" not in str(listing)
    res = client.get(f"{API}/integrations/connections/{row.pk}/resources").json()["results"]
    assert res[0]["selected"] is False
    bad = client.put(f"{API}/integrations/connections/{row.pk}/resources", {"resource_ids": ["nope"]}, format="json")
    assert bad.status_code == 400 and "resource_ids" in bad.json()["error"]["details"]["fields"]
    ok = client.put(f"{API}/integrations/connections/{row.pk}/resources", {"resource_ids": ["p1"]}, format="json")
    assert ok.status_code == 200 and ok.json()["resources"][0]["id"] == "p1"
    assert client.delete(f"{API}/integrations/connections/{row.pk}").status_code == 204
    assert client.delete(f"{API}/integrations/connections/{row.pk}").status_code == 204
    row.refresh_from_db()
    assert row.status == "revoked" and row.enc_access_token == "" and row.resources == []


def test_dash_f03_failures_and_access():
    founder, startup = _setup()
    client, cb, _ = _connect(founder, startup, code="boom")
    assert "reason=exchange_failed" in cb["Location"] and not Integration.objects.exists()
    res = client.post(
        f"{API}/integrations/oauth/start", {"provider": "notion", "startup_id": str(startup.pk)}, format="json"
    )
    state = parse_qs(urlparse(res.json()["authorize_url"]).query)["state"][0]
    denied = client.get(f"{API}/integrations/oauth/callback", {"error": "access_denied", "state": state})
    assert "reason=access_denied" in denied["Location"]
    OAuthState.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    other = client_for(UserFactory(role=Role.FOUNDER))
    assert (
        other.post(
            f"{API}/integrations/oauth/start", {"provider": "jira", "startup_id": str(startup.pk)}, format="json"
        ).status_code
        == 404
    )
    assert (
        client_for(UserFactory(role=Role.INVESTOR))
        .get(f"{API}/integrations/connections", {"startup_id": str(startup.pk)})
        .status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/integrations/oauth/start", {"provider": "slack", "startup_id": str(startup.pk)}, format="json"
        ).status_code
        == 400
    )


def test_dash_f03_token_refresh_and_expiry_failure():
    founder, startup = _setup()
    _connect(founder, startup)
    row = Integration.objects.get(startup=startup)
    old = row.enc_access_token
    Integration.objects.filter(pk=row.pk).update(token_expires_at=timezone.now() + timedelta(seconds=10))
    assert tokens.ensure_fresh(row.pk) != old
    fake = providers.get("oauth_atlassian").__wrapped__
    fake.fail_next("refresh")
    Integration.objects.filter(pk=row.pk).update(token_expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(tokens.IntegrationAuthError):
        tokens.ensure_fresh(row.pk)
    row.refresh_from_db()
    assert row.status == "error" and "Reconnect" in row.last_error


# ---- DASH-F04 (Core side) -------------------------------------------------------------------------------------


def _connected(provider="jira"):
    founder, startup = _setup()
    _connect(founder, startup, provider)
    row = Integration.objects.get(startup=startup, provider=provider)
    Integration.objects.filter(pk=row.pk).update(resources=[{"id": "p1", "name": "P", "type": "project"}])
    row.refresh_from_db()
    return founder, startup, row


def _mcp(provider="jira"):
    return providers.get(f"mcp_{provider}").__wrapped__


def test_dash_f04_sync_stores_and_dedupes_snapshots():
    from crowdraise.integrations import sync
    from crowdraise.integrations.models import ProgressSnapshot

    _, startup, row = _connected()
    assert sync.run(row.pk, "manual").status == "synced"
    first = ProgressSnapshot.objects.get()
    assert sync.run(row.pk, "scheduled").changed is False
    assert ProgressSnapshot.objects.count() == 1
    first.refresh_from_db()
    assert first.trigger == "scheduled" and first.metrics["sprint_name"] == "Sprint 4"
    from crowdraise.integrations.mcp import default_snapshot

    changed = default_snapshot("jira")
    changed["open_issues"] = 9
    _mcp().set_snapshot(changed)
    assert sync.run(row.pk, "live").changed is True and ProgressSnapshot.objects.count() == 2


def test_dash_f04_failures_keep_last_snapshot_and_notify_on_third():
    from crowdraise.integrations import sync
    from crowdraise.integrations.models import ProgressSnapshot
    from crowdraise.platform.providers.errors import ProviderError

    _, _, row = _connected()
    sync.run(row.pk, "manual")
    _mcp().fail_with(ProviderError("down"))
    for _ in range(3):
        assert sync.run(row.pk, "scheduled").status == "failed"
    row.refresh_from_db()
    assert row.consecutive_failures == 3 and row.status == "connected" and ProgressSnapshot.objects.count() == 1
    _mcp().set_snapshot({"provider": "jira", "bogus": True})
    assert sync.run(row.pk, "manual").status == "failed"
    row.refresh_from_db()
    assert "couldn't read" in row.last_error


def test_dash_f04_skips_without_resources_and_when_locked():
    from django.core.cache import cache

    from crowdraise.integrations import sync

    _, _, row = _connected()
    Integration.objects.filter(pk=row.pk).update(resources=[])
    assert sync.run(row.pk, "manual").status == "skipped"
    Integration.objects.filter(pk=row.pk).update(resources=[{"id": "p1", "name": "P", "type": "project"}])
    cache.add(sync.lock_key(row.pk), 1, 60)
    assert sync.run(row.pk, "manual").status == "skipped"
    cache.delete(sync.lock_key(row.pk))


def test_dash_f04_grants_are_single_use_and_expire():
    from crowdraise.integrations import grants
    from crowdraise.integrations.models import McpGrant
    from crowdraise.platform.errors import DomainError

    _, _, row = _connected()
    raw = grants.issue(row)
    assert McpGrant.objects.get().token_hash != raw
    out = grants.redeem(raw)
    assert out["provider"] == "jira" and out["access_token"].startswith("fake-access")
    with pytest.raises(DomainError) as exc:
        grants.redeem(raw)
    assert exc.value.status == 404
    old = grants.issue(row)
    McpGrant.objects.filter(consumed_at__isnull=True).update(expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(DomainError):
        grants.redeem(old)


def test_dash_f04_on_demand_sync_rate_limit_and_preconditions():
    from django.core.cache import cache

    founder, startup, row = _connected()
    cache.clear()
    client = client_for(founder)
    assert client.post(f"{API}/integrations/connections/{row.pk}/sync").status_code == 202
    limited = client.post(f"{API}/integrations/connections/{row.pk}/sync")
    assert limited.status_code == 429 and limited.json()["error"]["details"]["retry_after"] == 60
    Integration.objects.filter(pk=row.pk).update(resources=[])
    cache.clear()
    assert (
        client.post(f"{API}/integrations/connections/{row.pk}/sync").json()["error"]["code"] == "no_resources_selected"
    )
    assert (
        client_for(UserFactory(role=Role.FOUNDER)).post(f"{API}/integrations/connections/{row.pk}/sync").status_code
        == 404
    )
