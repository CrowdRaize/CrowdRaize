"""PoC expiry recomputation, daily warning/expiry/purge sweep, and Redis view flush (POC-F10)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import redis
import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise.events import services as events
from crowdraise.notifications import services as notifications
from crowdraise.poc import versions
from crowdraise.poc.models import PocSite, PocSiteStatus

logger = structlog.get_logger(__name__)

NEVER_PUBLISHED_TTL_DAYS = 90
PUBLISHED_IDLE_TTL_DAYS = 180
EXPIRY_WARN_DAYS = 7
EXPIRED_PURGE_DAYS = 30
NO_EXPIRY_STARTUP_STATUSES = frozenset({"published", "funded"})
LAST_VIEWED_KEY = "poc:lastviewed"
LAST_VIEWED_PROCESSING_PREFIX = "poc:lastviewed:processing:"


def _redis_client() -> Any:
    return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)


def recompute(poc: PocSite, *, save: bool = True, now: datetime | None = None) -> datetime | None:
    """Recompute `poc.expires_at` per D-21 rules and clear `expiry_warned_at` if pushed past 7 days."""
    current = now or timezone.now()
    startup_status = getattr(poc.startup, "status", "")

    if poc.published_at is None:
        anchor = poc.last_edited_at or poc.created_at or current
        new_exp: datetime | None = anchor + timedelta(days=NEVER_PUBLISHED_TTL_DAYS)
    elif poc.status == PocSiteStatus.LIVE and startup_status in NO_EXPIRY_STARTUP_STATUSES:
        new_exp = None
    else:
        activity = [d for d in (poc.last_viewed_at, poc.last_edited_at) if d]
        anchor = max(activity) if activity else (poc.published_at or poc.created_at or current)
        new_exp = anchor + timedelta(days=PUBLISHED_IDLE_TTL_DAYS)

    changed_fields: list[str] = []
    if poc.expires_at != new_exp:
        poc.expires_at = new_exp
        changed_fields.append("expires_at")

    if poc.expiry_warned_at is not None and (new_exp is None or new_exp > current + timedelta(days=EXPIRY_WARN_DAYS)):
        poc.expiry_warned_at = None
        changed_fields.append("expiry_warned_at")

    if save and changed_fields:
        changed_fields.append("updated_at")
        poc.save(update_fields=changed_fields)
    return new_exp


def expiry_daily(*, now: datetime | None = None) -> dict[str, int]:
    """Daily beat sweep: (a) 7-day warning, (b) expire past deadline, (c) purge 30d after expiry."""
    from crowdraise.poc import publishing

    current = now or timezone.now()
    warn_cutoff = current + timedelta(days=EXPIRY_WARN_DAYS)
    purge_cutoff = current - timedelta(days=EXPIRED_PURGE_DAYS)

    warned = 0
    expired = 0
    purged = 0

    active_statuses = (PocSiteStatus.DRAFT, PocSiteStatus.LIVE, PocSiteStatus.UNPUBLISHED)

    # (a) Warn sites expiring within 7 days (not yet warned)
    to_warn = PocSite.objects.select_related("startup").filter(
        status__in=active_statuses,
        expires_at__isnull=False,
        expires_at__gt=current,
        expires_at__lte=warn_cutoff,
        expiry_warned_at__isnull=True,
    )
    for poc in to_warn:
        assert poc.expires_at is not None  # noqa: S101
        with transaction.atomic():
            poc.expiry_warned_at = current
            poc.save(update_fields=["expiry_warned_at", "updated_at"])
            events.emit(
                "poc.expiring",
                {
                    "poc_id": poc.poc_id,
                    "startup_id": str(poc.startup_id),
                    "expires_at": poc.expires_at.isoformat(),
                },
            )
            notifications.notify(
                poc.startup.owner_id,
                "poc.expiring",
                body="Your PoC demo will expire in 7 days unless it is edited or viewed.",
                path=f"/startups/{poc.startup_id}/poc",
                dedupe_key=f"poc-expiring:{poc.id}:{poc.expires_at.date().isoformat()}",
            )
        warned += 1

    # (b) Expire sites past expires_at
    to_expire = PocSite.objects.select_related("startup").filter(
        status__in=active_statuses,
        expires_at__isnull=False,
        expires_at__lte=current,
    )
    for poc in to_expire:
        publishing.expire_site(poc, now=current)
        expired += 1

    # (c) Purge expired sites > 30 days past expired_at
    to_purge = PocSite.objects.filter(
        status=PocSiteStatus.EXPIRED,
        purged_at__isnull=True,
        expired_at__isnull=False,
        expired_at__lt=purge_cutoff,
    )
    for poc in to_purge:
        versions.purge(poc)
        publishing.delete_poc_objects(poc.poc_id)
        poc.purged_at = current
        poc.save(update_fields=["purged_at", "updated_at"])
        purged += 1

    logger.info("poc.expiry_daily", warned=warned, expired=expired, purged=purged)
    return {"warned": warned, "expired": expired, "purged": purged}


def _apply_processing_hash(client: Any, key: str) -> int:
    raw_map: dict[str, str] = client.hgetall(key)
    if not raw_map:
        client.delete(key)
        return 0

    parsed: dict[str, datetime] = {}
    for poc_id, raw_ts in raw_map.items():
        try:
            epoch = float(raw_ts)
        except (TypeError, ValueError):
            continue
        parsed[str(poc_id)] = datetime.fromtimestamp(epoch, tz=UTC)

    if not parsed:
        client.delete(key)
        return 0

    sites = list(PocSite.objects.select_related("startup").filter(poc_id__in=list(parsed.keys())))
    updated_sites: list[PocSite] = []
    now = timezone.now()
    for site in sites:
        viewed_at = parsed.get(site.poc_id)
        if viewed_at is None:
            continue
        if site.last_viewed_at is None or viewed_at > site.last_viewed_at:
            site.last_viewed_at = viewed_at
            site.updated_at = now
            updated_sites.append(site)

    if updated_sites:
        PocSite.objects.bulk_update(updated_sites, ["last_viewed_at", "updated_at"])
        for site in updated_sites:
            recompute(site, save=True, now=now)

    client.delete(key)
    return len(updated_sites)


def flush_views() -> int:
    """Drain Redis `poc:lastviewed` into `PocSite.last_viewed_at` with crash-safe rename."""
    client = _redis_client()
    total_updated = 0

    # First recover any leftover processing keys from an earlier crashed run
    leftover_keys = sorted(str(k) for k in client.scan_iter(match=f"{LAST_VIEWED_PROCESSING_PREFIX}*"))
    for key in leftover_keys:
        total_updated += _apply_processing_hash(client, key)

    processing_key = f"{LAST_VIEWED_PROCESSING_PREFIX}{int(time.time() * 1000)}"
    try:
        client.rename(LAST_VIEWED_KEY, processing_key)
    except redis.ResponseError as exc:
        if "no such key" in str(exc).lower():
            return total_updated
        raise

    total_updated += _apply_processing_hash(client, processing_key)
    return total_updated
