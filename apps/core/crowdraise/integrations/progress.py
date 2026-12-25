"""Progress read model, access rule and live-refresh interest (DASH-F05)."""

import logging
import re
import time
import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

import redis
from django.conf import settings
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.dashboards import readers
from crowdraise.integrations import constants as c
from crowdraise.integrations import health
from crowdraise.integrations.models import Integration, ProgressSnapshot

logger = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=30)
INTEREST_KEY = "progress:interest"
INTEREST_SECONDS = 300


def can_view(user: User, startup_id: UUID) -> bool:
    """Owner, or an investor with a live contract or an open deal on the startup. Everyone else: no."""
    if user.status != UserStatus.ACTIVE:
        return False
    if readers.startup_owner_id(startup_id) == user.pk:
        return True
    if user.role != Role.INVESTOR:
        return False
    return readers.has_contract_with_startup(user, startup_id) or readers.has_deal_with_startup(user, startup_id)


def can_view_id(user_id: UUID, startup_id: UUID) -> bool:
    user = User.objects.filter(pk=user_id).first()
    return user is not None and can_view(user, startup_id)


def latest_snapshots(startup_id: UUID) -> dict[str, ProgressSnapshot]:
    rows = (
        ProgressSnapshot.objects.filter(startup_id=startup_id)
        .order_by("provider", "-fetched_at")
        .distinct("provider")
        .select_related("integration")
    )
    return {r.provider: r for r in rows}


def _iso(value: Any) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _pct(value: Any) -> str | None:
    return None if value is None else f"{Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}"


def for_assistant(startup_id: UUID) -> dict[str, Any]:
    """The progress payload without any access check; callers apply their own rule and wrap text as data."""
    now = timezone.now()
    snaps = latest_snapshots(startup_id)
    statuses = dict(Integration.objects.filter(startup_id=startup_id).values_list("provider", "status"))
    jira = snaps.get(c.JIRA)
    notion = snaps.get(c.NOTION)
    jira_block = None
    if jira is not None:
        m = jira.metrics
        jira_block = {
            "sprint_name": m.get("sprint_name"),
            "sprint_start": m.get("sprint_start"),
            "sprint_end": m.get("sprint_end"),
            "completion_pct": _pct(m.get("sprint_completion_pct")),
            "completion_basis": m.get("completion_basis"),
            "velocity": m.get("velocity", []),
            "open_issues": m.get("open_issues", 0),
            "blockers": m.get("blockers", []),
            "recent_issues": jira.items,
        }
    notion_block = None
    if notion is not None:
        m = notion.metrics
        notion_block = {
            "page_count": m.get("page_count", 0),
            "pages_by_status": m.get("pages_by_status", {}),
            "milestone_notes": m.get("milestone_notes", []),
        }
    shown = [s for s in (jira, notion) if s is not None]
    stale = any(now - s.fetched_at > STALE_AFTER or s.integration.status != c.CONNECTED for s in shown)
    return {
        "startup_id": str(startup_id),
        "jira": jira_block,
        "notion": notion_block,
        "indicator": health.indicator(jira.metrics, jira.fetched_at, now) if jira else "unknown",
        "fetched_at": _iso(max((s.fetched_at for s in shown), default=None)),
        "stale": stale,
        "connections": {p: statuses.get(p) for p in c.PROVIDERS},
    }


# ---- live-refresh interest (DASH-A6) ------------------------------------------------------------------------


def _redis() -> redis.Redis:
    return redis.Redis.from_url(settings.AI_QUOTA_REDIS_URL, socket_connect_timeout=1, socket_timeout=1)


def register_interest(startup_id: UUID) -> int:
    try:
        _redis().zadd(INTEREST_KEY, {str(startup_id): time.time() + INTEREST_SECONDS})
    except (redis.RedisError, OSError):
        logger.warning("progress.interest_failed")
    return INTEREST_SECONDS


def interested_startups() -> list[UUID]:
    client = _redis()
    client.zremrangebyscore(INTEREST_KEY, "-inf", time.time())
    members: list[Any] = list(client.zrange(INTEREST_KEY, 0, -1))
    return [UUID(m.decode() if isinstance(m, bytes) else str(m)) for m in members]


def authorize_channel(user_id: UUID, channel: str) -> bool:
    match = re.fullmatch(r"progress:([0-9a-f-]{36})", channel)
    if match is None:
        return False
    try:
        return can_view_id(user_id, uuid.UUID(match.group(1)))
    except ValueError:
        return False


def live_tick(limit: int = 50) -> int:
    """Enqueue at most one live poll per integration per minute for startups someone is watching."""
    from django.core.cache import cache

    from crowdraise.integrations.tasks import sync_one

    queued = 0
    for startup_id in interested_startups():
        for integration in Integration.objects.filter(startup_id=startup_id, status=c.CONNECTED):
            if queued >= limit:
                return queued
            if integration.resources and cache.add(f"integ:live:{integration.pk}", 1, 60):
                sync_one.delay(str(integration.pk), "live")
                queued += 1
    return queued
