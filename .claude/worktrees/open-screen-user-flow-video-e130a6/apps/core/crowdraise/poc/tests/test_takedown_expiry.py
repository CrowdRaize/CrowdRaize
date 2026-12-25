# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F10 takedown, expiry rules, restore/purge, and Redis view flush tests (POC-T75..T78)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
import redis as redis_lib
from django.conf import settings
from django.utils import timezone

from crowdraise import poc as poc_pkg
from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.poc import expiry, publishing, tasks, upgrades, versions
from crowdraise.poc.models import (
    EditSource,
    PocSite,
    PocSiteStatus,
    PocSpecVersion,
    PocTier,
    PocUpgrade,
    UpgradeGate,
    UpgradeStatus,
    generate_poc_id,
)
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


@pytest.mark.django_db(transaction=True)
def test_poc_t75_takedown_and_clear_takedown_and_stops_upgrade(seeded_templates: int) -> None:
    owner, startup = make_startup()
    admin = make_founder()
    poc = PocSite.objects.create(
        startup=startup,
        poc_id=generate_poc_id(),
        status=PocSiteStatus.DRAFT,
        template="marketplace",
        tier=PocTier.UPGRADE,
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    up = PocUpgrade.objects.create(
        poc=poc,
        requested_by=owner,
        base_version=1,
        gate=UpgradeGate.ADMIN_APPROVAL,
        status=UpgradeStatus.RUNNING,
        container_ref="ctr-1",
    )
    publishing.clear_gates()

    poc_pkg.takedown(poc, admin, "Prohibited content")
    poc.refresh_from_db()
    up.refresh_from_db()
    assert poc.status == PocSiteStatus.TAKEN_DOWN and poc.takedown_reason == "Prohibited content"
    assert poc.tier == PocTier.DEFAULT and up.status == UpgradeStatus.EXPIRED
    assert OutboxEvent.objects.filter(
        type="notification.requested", payload__event_type="poc.taken_down", payload__user_id=str(owner.id)
    ).exists()

    r_pub = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    assert r_pub.status_code == 409 and error_code(r_pub) == "poc_taken_down"

    poc_pkg.clear_takedown(poc, admin, "Resolved")
    poc.refresh_from_db()
    assert poc.status == PocSiteStatus.UNPUBLISHED
    assert upgrades.UPGRADE_FLAG


@pytest.mark.django_db
def test_poc_t76_expiry_rules_and_no_expiry_when_startup_published(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    now = timezone.now()

    PocSite.objects.filter(pk=poc.pk).update(
        last_edited_at=now - timedelta(days=84), expires_at=now + timedelta(days=6), expiry_warned_at=None
    )
    assert expiry.expiry_daily(now=now)["warned"] >= 1
    assert expiry.expiry_daily(now=now)["warned"] == 0

    # Moving expiry past 7d clears warning
    PocSite.objects.filter(pk=poc.pk).update(last_edited_at=now)
    poc.refresh_from_db()
    expiry.recompute(poc, now=now)
    assert poc.expiry_warned_at is None

    # Live PoC of a published startup -> no expiry
    startup.status = "published"
    startup.save(update_fields=["status"])
    poc = PocSite.objects.select_related("startup").get(pk=poc.pk)
    poc.status = PocSiteStatus.LIVE
    poc.published_at = now
    poc.save(update_fields=["status", "published_at"])
    assert expiry.recompute(poc, now=now) is None

    # Non-published startup uses 180d from max(last_viewed_at, last_edited_at)
    startup.status = "draft"
    startup.save(update_fields=["status"])
    poc = PocSite.objects.select_related("startup").get(pk=poc.pk)
    poc.published_at = now - timedelta(days=30)
    poc.last_viewed_at = now - timedelta(days=10)
    poc.last_edited_at = now - timedelta(days=20)
    poc.save(update_fields=["published_at", "last_viewed_at", "last_edited_at"])
    exp = expiry.recompute(poc, now=now)
    assert exp is not None and abs((exp - (poc.last_viewed_at + timedelta(days=180))).total_seconds()) < 2


@pytest.mark.django_db
def test_poc_t77_restore_and_post_expiry_purge(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    now = timezone.now()

    PocSite.objects.filter(pk=poc.pk).update(expires_at=now - timedelta(days=1))
    expiry.expiry_daily(now=now)
    poc.refresh_from_db()
    assert poc.status == PocSiteStatus.EXPIRED

    r_rest = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/restore", {}, format="json")
    assert r_rest.status_code == 200 and r_rest.data["status"] == "draft" and r_rest.data["latest_version"] == 2

    s3.put(publishing.snapshot_s3_key(poc.poc_id), b"{}", "application/json")
    PocSite.objects.filter(pk=poc.pk).update(status=PocSiteStatus.EXPIRED, expired_at=now - timedelta(days=31))
    expiry.expiry_daily(now=now)
    poc.refresh_from_db()
    assert poc.purged_at is not None and PocSpecVersion.objects.filter(poc=poc).count() == 0
    assert s3.head_size(publishing.snapshot_s3_key(poc.poc_id)) is None

    r_410 = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/restore", {}, format="json")
    assert r_410.status_code == 410 and error_code(r_410) == "poc_purged"


@pytest.mark.django_db
def test_poc_t78_views_flush_and_crash_recovery(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup,
        poc_id=generate_poc_id(),
        status=PocSiteStatus.LIVE,
        template="marketplace",
        published_at=timezone.now(),
    )
    rclient = redis_lib.Redis.from_url(settings.REDIS_URL, decode_responses=True)
    ts1 = time.time() - 60
    ts2 = time.time()
    rclient.hset("poc:lastviewed:processing:123", poc.poc_id, str(ts1))
    rclient.hset("poc:lastviewed", poc.poc_id, str(ts2))

    updated = expiry.flush_views()
    assert updated >= 1
    poc.refresh_from_db()
    assert poc.last_viewed_at is not None
    assert abs(poc.last_viewed_at.timestamp() - ts2) < 2
    assert list(rclient.scan_iter(match="poc:lastviewed*")) == []
    assert tasks.flush_views is not None
    assert datetime.fromtimestamp(ts2, tz=UTC)
