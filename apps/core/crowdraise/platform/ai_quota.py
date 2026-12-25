"""Per-user daily AI token quota (PLAT-F10), kept in Redis under `ai_quota:{user_id}:{YYYYMMDD}` (UTC day).

    ai_quota.check(user.id)                 # before the LLM call: raises AIQuotaExceeded (429) when used >= limit
    ai_quota.charge(user.id, tokens_used)   # after it: atomic INCRBY, returns the day's total

`user_id=None` is a system action and skips the quota. With Redis down `check` allows the call and `charge` drops
the count (both log a warning): availability wins, the AI budget in PLAT-F21 is the hard cost cap.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import redis
import structlog
from django.conf import settings

from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

KEY_TTL_SECONDS = 48 * 3600
UserId = str | UUID

_clients: dict[str, redis.Redis] = {}


class AIQuotaExceeded(DomainError):  # noqa: N818 - public name fixed by the spec
    def __init__(self, limit: int, used: int, resets_at: str) -> None:
        super().__init__(
            "ai_quota_exceeded",
            "You have reached today's AI usage limit. It resets at midnight UTC.",
            429,
            {"limit": limit, "used": used, "resets_at": resets_at},
        )


def _default_limit(user_id: UserId) -> int:
    return int(settings.AI_DAILY_TOKEN_QUOTA)


_limit_resolver: Callable[[UserId], int] = _default_limit


def register_limit_resolver(fn: Callable[[UserId], int]) -> None:
    """Replace how a user's daily limit is found (for per-user overrides set by an admin). The last one wins."""
    global _limit_resolver
    _limit_resolver = fn


def _client() -> redis.Redis:
    url = str(settings.AI_QUOTA_REDIS_URL)
    if url not in _clients:
        _clients[url] = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)
    return _clients[url]


def _day(now: datetime) -> str:
    return now.strftime("%Y%m%d")


def _key(user_id: UserId, now: datetime) -> str:
    return f"ai_quota:{user_id}:{_day(now)}"


def _next_midnight(now: datetime) -> str:
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.strftime("%Y-%m-%dT%H:%M:%SZ")


def _used(user_id: UserId, now: datetime) -> int:
    raw = _client().get(_key(user_id, now))
    return int(raw) if raw else 0


def check(user_id: UserId | None) -> None:
    """Raise `AIQuotaExceeded` when today's usage has reached the limit. Returns None otherwise."""
    if user_id is None:
        return
    now = datetime.now(UTC)
    try:
        used = _used(user_id, now)
    except (redis.RedisError, OSError):
        logger.warning("ai_quota.unavailable", operation="check")
        return
    limit = _limit_resolver(user_id)
    if used >= limit:
        raise AIQuotaExceeded(limit, used, _next_midnight(now))


def charge(user_id: UserId | None, tokens: int) -> int:
    """Add `tokens` to today's total and return the new total (0 for a system action or when Redis is down)."""
    if isinstance(tokens, bool) or not isinstance(tokens, int):
        raise TypeError("tokens must be an int")
    if tokens < 0:
        raise ValueError("tokens must not be negative")
    if user_id is None:
        return 0
    now = datetime.now(UTC)
    try:
        pipe = _client().pipeline(transaction=True)
        pipe.incrby(_key(user_id, now), tokens)
        pipe.expire(_key(user_id, now), KEY_TTL_SECONDS)
        total: Any = pipe.execute()[0]
    except (redis.RedisError, OSError):
        logger.warning("ai_quota.unavailable", operation="charge", tokens=tokens)
        return 0
    return int(total)


def usage(user_id: UserId) -> dict[str, Any]:
    """`{"limit", "used", "resets_at"}` for today. `used` is 0 when Redis is down."""
    now = datetime.now(UTC)
    try:
        used = _used(user_id, now)
    except (redis.RedisError, OSError):
        logger.warning("ai_quota.unavailable", operation="usage")
        used = 0
    return {"limit": _limit_resolver(user_id), "used": used, "resets_at": _next_midnight(now)}
