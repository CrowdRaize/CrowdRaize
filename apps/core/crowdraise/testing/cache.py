"""A real Redis cache with cleanup limited to one test run's namespace."""

import re
from typing import Any

from django.core.cache.backends.redis import RedisCache


class IsolatedRedisCache(RedisCache):
    def __init__(self, server: Any, params: dict[str, Any]) -> None:
        super().__init__(server, params)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", self.key_prefix):
            raise ValueError("Test caches require a nonempty namespace without Redis glob characters.")

    def clear(self) -> None:
        # Django's RedisCache.clear() uses FLUSHDB even when KEY_PREFIX is set. Delete only our keys,
        # including all cache versions, so parallel pytest processes and the local app retain their state.
        client = self._cache.get_client(write=True)
        keys = list(client.scan_iter(match=f"{self.key_prefix}:*", count=1000))
        if keys:
            client.delete(*keys)
