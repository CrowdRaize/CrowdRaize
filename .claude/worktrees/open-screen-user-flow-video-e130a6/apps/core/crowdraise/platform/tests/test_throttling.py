"""PLAT-F10 tests: throttle classes, client IP rules, AI token quota."""

import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock
from uuid import uuid4

import pytest
import time_machine
from django.core.cache import cache
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User
from crowdraise.platform import ai_quota
from crowdraise.platform.throttling import client_ip

pytestmark = pytest.mark.urls("crowdraise.platform.tests.urls")

AUTH = "/api/v1/test/throttle/auth"
AI = "/api/v1/test/throttle/ai"
UPLOAD = "/api/v1/test/throttle/upload"
PAYMENT = "/api/v1/test/throttle/payment"
REFRESH = "/api/v1/test/throttle/refresh"
DEFAULT = "/api/v1/test/throttle/default"


def hit(url: str, ip: str = "5.5.5.5", user: User | None = None, **extra: Any) -> Any:
    client = APIClient()
    if user:
        client.force_authenticate(user)
    headers: dict[str, Any] = {"REMOTE_ADDR": ip, **extra}
    return client.generic("GET", url, **headers)


@pytest.fixture
def user() -> User:
    return User(id=uuid4(), email="t@example.com", role=Role.FOUNDER)  # not saved: throttles only read `pk`


def test_plat_f10_t01_auth_ip_limit() -> None:
    assert [hit(AUTH).status_code for _ in range(10)] == [200] * 10
    response = hit(AUTH)
    assert response.status_code == 429
    body = response.json()["error"]
    assert body["code"] == "rate_limited" and body["details"]["retry_after"] > 0
    assert int(response["Retry-After"]) > 0


def test_plat_f10_t02_separate_ips() -> None:
    assert all(hit(AUTH, ip="1.1.1.1").status_code == 200 for _ in range(10))
    assert all(hit(AUTH, ip="2.2.2.2").status_code == 200 for _ in range(10))


def test_plat_f10_t03_ai_user_limit(user: User) -> None:
    assert [hit(AI, user=user).status_code for _ in range(30)] == [200] * 30
    assert hit(AI, user=user).status_code == 429
    other = User(id=uuid4(), email="o@example.com", role=Role.FOUNDER)
    assert hit(AI, user=other).status_code == 200  # another user, same IP: own counter


@pytest.mark.parametrize("url", [UPLOAD, PAYMENT])
def test_plat_f10_t04_hourly_limits(url: str, user: User) -> None:
    with time_machine.travel("2026-03-01 10:00:00+00:00", tick=False) as traveller:
        assert [hit(url, user=user).status_code for _ in range(20)] == [200] * 20
        assert hit(url, user=user).status_code == 429
        traveller.shift(timedelta(minutes=59))
        assert hit(url, user=user).status_code == 429
        traveller.shift(timedelta(minutes=2))  # the hour has passed
        assert hit(url, user=user).status_code == 200


def test_plat_f10_t05_env_override(settings: Any) -> None:
    settings.THROTTLE_AUTH_IP = "2/min"
    assert [hit(AUTH).status_code for _ in range(3)] == [200, 200, 429]


def test_plat_f10_refresh_has_its_own_looser_budget() -> None:
    # Token refresh runs on every page load: it must not share the login limit (10/min) and must allow many more.
    assert [hit(REFRESH).status_code for _ in range(60)] == [200] * 60
    assert [hit(AUTH).status_code for _ in range(10)] == [200] * 10  # the login counter is untouched


def test_plat_f10_refresh_limit_is_configurable(settings: Any) -> None:
    settings.THROTTLE_REFRESH_IP = "2/min"
    assert [hit(REFRESH).status_code for _ in range(3)] == [200, 200, 429]


def test_plat_f10_default_throttle_is_global(settings: Any) -> None:
    settings.THROTTLE_GLOBAL = "3/min"
    assert [hit(DEFAULT).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_plat_f10_t06_forwarded_for_ignored_by_default(settings: Any) -> None:
    settings.TRUSTED_PROXY_COUNT = 0
    statuses = [hit(AUTH, ip="7.7.7.7", HTTP_X_FORWARDED_FOR=f"1.2.3.{i}").status_code for i in range(11)]
    assert statuses == [200] * 10 + [429]  # a new forged address per request buys nothing
    assert cache.get("throttle_auth_ip_ip:7.7.7.7") is not None


def test_plat_f10_t07_forwarded_for_trusted(settings: Any) -> None:
    settings.TRUSTED_PROXY_COUNT = 1
    # The client forges the left entry; the proxy-appended right entry (10.0.0.1) is the key.
    assert (
        client_ip(mock.Mock(META={"REMOTE_ADDR": "172.16.0.1", "HTTP_X_FORWARDED_FOR": "9.9.9.9, 10.0.0.1"}))
        == "10.0.0.1"
    )
    statuses = [hit(AUTH, HTTP_X_FORWARDED_FOR=f"9.9.9.{i}, 10.0.0.1").status_code for i in range(11)]
    assert statuses == [200] * 10 + [429]
    assert hit(AUTH, HTTP_X_FORWARDED_FOR="9.9.9.9, 10.0.0.2").status_code == 200


def test_plat_f10_client_ip_rules(settings: Any) -> None:
    def ip(forwarded: str | None, trusted: int) -> str:
        settings.TRUSTED_PROXY_COUNT = trusted
        meta = {"REMOTE_ADDR": "172.16.0.1"}
        if forwarded is not None:
            meta["HTTP_X_FORWARDED_FOR"] = forwarded
        return client_ip(mock.Mock(META=meta))

    assert ip("1.1.1.1", 0) == "172.16.0.1"
    assert ip(None, 1) == "172.16.0.1"
    assert ip("1.1.1.1, 2.2.2.2, 3.3.3.3", 2) == "2.2.2.2"
    assert ip("3.3.3.3", 2) == "172.16.0.1"  # fewer entries than trusted proxies: header is not believable
    assert ip("", 1) == "172.16.0.1"


def test_plat_f10_throttle_fails_open_without_redis(settings: Any, json_logs: list[dict[str, Any]]) -> None:
    with mock.patch.object(cache, "get", side_effect=ConnectionError("redis down")):
        assert hit(AUTH).status_code == 200
    assert any(r.get("event") == "throttle.unavailable" for r in json_logs)


# --- AI quota ---


def uid() -> str:
    return str(uuid4())


def test_plat_f10_t08_quota_under_limit() -> None:
    u = uid()
    assert ai_quota.charge(u, 1000) == 1000
    ai_quota.check(u)
    usage = ai_quota.usage(u)
    assert usage["used"] == 1000 and usage["limit"] == 200000


def test_plat_f10_t09_quota_exceeded() -> None:
    u = uid()
    with time_machine.travel("2026-12-02 15:30:00+00:00", tick=False):
        ai_quota.charge(u, 200000)
        with pytest.raises(ai_quota.AIQuotaExceeded) as caught:
            ai_quota.check(u)
    error = caught.value
    assert error.code == "ai_quota_exceeded" and error.status == 429
    assert error.message == "You have reached today's AI usage limit. It resets at midnight UTC."
    assert error.details == {"limit": 200000, "used": 200000, "resets_at": "2026-12-03T00:00:00Z"}


def test_plat_f10_t10_daily_reset() -> None:
    u = uid()
    with time_machine.travel("2026-12-02 23:59:00+00:00", tick=False) as traveller:
        ai_quota.charge(u, 250000)
        with pytest.raises(ai_quota.AIQuotaExceeded):
            ai_quota.check(u)
        traveller.shift(timedelta(minutes=2))
        ai_quota.check(u)
        assert ai_quota.usage(u)["used"] == 0


def test_plat_f10_t11_negative_charge() -> None:
    with pytest.raises(ValueError):
        ai_quota.charge(uid(), -5)
    with pytest.raises(TypeError):
        ai_quota.charge(uid(), 1.5)  # type: ignore[arg-type]


def test_plat_f10_t12_redis_down(settings: Any, json_logs: list[dict[str, Any]]) -> None:
    settings.AI_QUOTA_REDIS_URL = "redis://localhost:1/0"
    u = uid()
    ai_quota.check(u)  # allowed
    assert ai_quota.charge(u, 100) == 0  # dropped
    assert ai_quota.usage(u)["used"] == 0
    operations = [r["operation"] for r in json_logs if r.get("event") == "ai_quota.unavailable"]
    assert operations == ["check", "charge", "usage"]


def test_plat_f10_t13_system_calls() -> None:
    with mock.patch.object(ai_quota, "_client") as client:
        ai_quota.check(None)
        assert ai_quota.charge(None, 500) == 0
    client.assert_not_called()


def test_plat_f10_t14_concurrent_charges() -> None:
    u = uid()
    barrier = threading.Barrier(20)

    def work() -> None:
        barrier.wait()
        ai_quota.charge(u, 10)

    threads = [threading.Thread(target=work) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert ai_quota.usage(u)["used"] == 200


def test_plat_f10_limit_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    u = uid()
    monkeypatch.setattr(ai_quota, "_limit_resolver", ai_quota._limit_resolver)
    ai_quota.register_limit_resolver(lambda user_id: 50 if user_id == u else 10)
    ai_quota.charge(u, 49)
    ai_quota.check(u)
    ai_quota.charge(u, 1)
    with pytest.raises(ai_quota.AIQuotaExceeded) as caught:
        ai_quota.check(u)
    assert caught.value.details["limit"] == 50


def test_plat_f10_key_expires_in_48_hours() -> None:
    u = uid()
    now = datetime.now(UTC)
    ai_quota.charge(u, 1)
    ttl = ai_quota._client().ttl(f"ai_quota:{u}:{now.strftime('%Y%m%d')}")
    assert 47 * 3600 < ttl <= 48 * 3600
