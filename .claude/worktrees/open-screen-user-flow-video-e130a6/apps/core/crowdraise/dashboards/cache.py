"""30 s per-user dashboard cache (DASH-A5). DASH-F06 invalidates before it pushes."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from django.core.cache import cache

from crowdraise.dashboards.constants import CACHE_TTL_SECONDS


def _key(role: str, user_id: UUID | str) -> str:
    return f"dash:{role}:{user_id}"


def get_or_build(role: str, user_id: UUID | str, builder: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    key = _key(role, user_id)
    hit = cache.get(key)
    if hit is not None:
        return dict(hit)
    value = builder()
    cache.set(key, value, CACHE_TTL_SECONDS)
    return value


def invalidate(role: str, user_id: UUID | str) -> None:
    cache.delete(_key(role, user_id))
