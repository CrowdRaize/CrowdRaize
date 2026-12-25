"""Coalesced `dashboard.invalidate` pushes (DASH-F06 rule 3, DASH-A17). Failures never reach the caller."""

import logging
from collections.abc import Iterable
from uuid import UUID

import redis
from django.conf import settings

from crowdraise.dashboards import cache
from crowdraise.platform import rt

logger = logging.getLogger(__name__)
PENDING_SECONDS = 30
FLUSH_LOCK_SECONDS = 5


def _redis() -> redis.Redis:
    return redis.Redis.from_url(settings.AI_QUOTA_REDIS_URL, socket_connect_timeout=1, socket_timeout=1)


def _clear_caches(user_id: UUID) -> None:
    for role in ("founder", "investor"):
        cache.invalidate(role, user_id)


def invalidate(user_ids: Iterable[UUID], sections: Iterable[str]) -> None:
    from crowdraise.dashboards.tasks import flush_invalidate

    names = list(sections)
    for user_id in user_ids:
        try:
            _clear_caches(user_id)
            client = _redis()
            pending = f"dash:pending:{user_id}"
            client.sadd(pending, *names)
            client.expire(pending, PENDING_SECONDS)
            if client.set(f"dash:flush:{user_id}", 1, nx=True, ex=FLUSH_LOCK_SECONDS):
                flush_invalidate.apply_async(args=(str(user_id),), countdown=1)
        except Exception:
            logger.warning("dashboards.invalidate_failed", extra={"user_id": str(user_id)})


def flush(user_id: UUID) -> int:
    """Publish the union of pending sections once; returns how many sections were sent."""
    sent = 0
    try:
        client = _redis()
        pending = f"dash:pending:{user_id}"
        pipe = client.pipeline(transaction=True)
        pipe.smembers(pending)
        pipe.delete(pending)
        members = pipe.execute()[0]
        names = sorted(m.decode() if isinstance(m, bytes) else str(m) for m in members)
        _clear_caches(user_id)
        if names:
            rt.publish(f"dashboard:{user_id}", "dashboard.invalidate", {"sections": names})
            sent = len(names)
        client.delete(f"dash:flush:{user_id}")
        if client.exists(pending):
            invalidate([user_id], [])
    except Exception:
        logger.warning("dashboards.flush_failed", extra={"user_id": str(user_id)})
    return sent
