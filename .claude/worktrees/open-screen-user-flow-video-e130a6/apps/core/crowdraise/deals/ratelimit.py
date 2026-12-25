"""Message flood limit: 20 messages per 10 seconds per user, a Redis sliding window shared by REST and WebSocket."""

import time
import uuid

import redis
import structlog

from crowdraise.platform import rt

logger = structlog.get_logger(__name__)

LIMIT = 20
WINDOW_SECONDS = 10


def check_message_rate(user_id: uuid.UUID) -> int:
    """Record one message for `user_id`: 0 when allowed, else the seconds to wait. Fails open if Redis is down."""
    key = f"deals:msgrate:{user_id}"
    now = time.time()
    member = f"{now}:{uuid.uuid4()}"
    try:
        pipe = rt._redis().pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, now - WINDOW_SECONDS)
        pipe.zadd(key, {member: now})
        pipe.zcard(key)
        pipe.expire(key, WINDOW_SECONDS + 1)
        _, _, count, _ = pipe.execute()
        if count <= LIMIT:
            return 0
        client = rt._redis()
        client.zrem(key, member)
        oldest = client.zrange(key, 0, 0, withscores=True)
        wait = WINDOW_SECONDS - (now - float(oldest[0][1])) if oldest else 1
        return max(1, int(wait) + 1)
    except (redis.RedisError, OSError):
        logger.warning("deals.ratelimit_unavailable")
        return 0


def allow_message(user_id: uuid.UUID) -> bool:
    return check_message_rate(user_id) == 0
