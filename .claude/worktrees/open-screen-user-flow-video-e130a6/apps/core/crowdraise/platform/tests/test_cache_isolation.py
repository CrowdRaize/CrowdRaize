"""Concurrent test cleanup must not erase another login's MFA challenge."""

from typing import Any
from uuid import uuid4

from django.core.cache.backends.redis import RedisCache

from crowdraise.accounts.models import User
from crowdraise.auth import mfa
from crowdraise.testing.cache import IsolatedRedisCache


def test_cache_cleanup_preserves_another_runs_mfa_challenge(settings: Any, monkeypatch: Any) -> None:
    location = settings.CACHES["default"]["LOCATION"]
    login_cache = RedisCache(location, {"KEY_PREFIX": f"login-{uuid4().hex}"})
    test_cache = IsolatedRedisCache(location, {"KEY_PREFIX": f"test-{uuid4().hex}"})
    monkeypatch.setattr(mfa, "cache", login_cache)
    user = User(id=uuid4())
    token = mfa.create_challenge(user)
    test_cache.set("old-throttle", 10)
    test_cache.set("old-version", 20, version=2)
    try:
        test_cache.clear()
        assert mfa.read_challenge(token) == str(user.pk)
        assert test_cache.get("old-throttle") is None
        assert test_cache.get("old-version", version=2) is None
        assert mfa.consume_challenge(token) is True
        assert mfa.consume_challenge(token) is False
    finally:
        login_cache.delete(mfa._challenge_key(token))
        test_cache.delete("old-throttle")
        test_cache.delete("old-version", version=2)
