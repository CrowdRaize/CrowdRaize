"""PLAT-F09 tests: provider registry, modes, circuit breaker."""

from typing import Any

import pytest
import time_machine
from django.test import Client

from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderNotConfigured, ProviderUnavailable, testing
from crowdraise.platform.tests.testapp.providers import EchoProvider, FakeEchoProvider, RealEchoProvider

TEST_URLS = "crowdraise.platform.tests.urls"


def open_breaker(instance: FakeEchoProvider) -> None:
    instance.fail_times = 5
    for _ in range(5):
        with pytest.raises(ProviderError):
            providers.get("echo").echo(text="x")


def test_plat_f09_t01_fake_by_default() -> None:
    echo = providers.get("echo")
    assert isinstance(echo, providers.GuardedProvider)
    assert echo.echo(text="hello") == {"echo": "hello", "provider": "fake"}
    assert echo.calls == [("echo", {"text": "hello"})]
    assert providers.get("echo") is echo  # cached singleton


def test_plat_f09_t02_per_provider_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROVIDER_ECHO", "real")
    assert providers.get("echo").echo(text="a")["provider"] == "real"
    assert providers.modes()["echo"] == "real"


def test_plat_f09_t03_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    with testing.registered("nada", interface=EchoProvider, real=None, fake=FakeEchoProvider):
        monkeypatch.setenv("PROVIDER_NADA", "real")
        with pytest.raises(ProviderNotConfigured) as caught:
            providers.get("nada")
        assert caught.value.code == "provider_not_configured" and caught.value.status == 503
        assert providers.modes()["nada"] == "unconfigured"
    assert "nada" not in providers.modes()


@pytest.mark.urls(TEST_URLS)
def test_plat_f09_t03b_not_configured_via_view(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    from crowdraise.platform import providers as registry

    saved = registry._registry["echo"]
    registry._registry["echo"] = type(saved)(saved.name, saved.interface, None, saved.fake, saved.timeout_s)
    try:
        monkeypatch.setenv("PROVIDER_ECHO", "real")
        response = client.get("/api/v1/test/provider-echo")
    finally:
        registry._registry["echo"] = saved
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_not_configured"


def test_plat_f09_t04_unknown_name() -> None:
    with pytest.raises(KeyError):
        providers.get("nope")


def test_plat_f09_t05_breaker_opens_after_five_failures() -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    open_breaker(instance)
    instance.fail_times = 0
    with pytest.raises(ProviderUnavailable) as caught:
        providers.get("echo").echo(text="x")
    assert len(instance.calls) == 5  # the sixth call never reached the adapter
    assert caught.value.code == "provider_unavailable" and caught.value.status == 503
    assert caught.value.message == "Echo is temporarily unavailable. Please try again shortly."
    assert caught.value.details["provider"] == "echo"


def test_plat_f09_t06_half_open_recovers() -> None:
    with time_machine.travel("2026-01-01 12:00:00+00:00", tick=False) as traveller:
        instance = providers.get("echo").__wrapped__
        assert isinstance(instance, FakeEchoProvider)
        open_breaker(instance)
        instance.fail_times = 0
        traveller.shift(31)
        assert providers.get("echo").echo(text="back")["echo"] == "back"
        for _ in range(3):  # closed again: later calls pass
            providers.get("echo").echo(text="more")
    assert len(instance.calls) == 9


def test_plat_f09_t07_half_open_fails_again() -> None:
    with time_machine.travel("2026-01-01 12:00:00+00:00", tick=False) as traveller:
        instance = providers.get("echo").__wrapped__
        assert isinstance(instance, FakeEchoProvider)
        open_breaker(instance)
        traveller.shift(31)
        instance.fail_times = 1
        with pytest.raises(ProviderError):  # the trial call fails and the caller sees why
            providers.get("echo").echo(text="x")
        with pytest.raises(ProviderUnavailable):  # open again, adapter not called
            providers.get("echo").echo(text="x")
    assert len(instance.calls) == 6


def test_plat_f09_t08_domain_error_not_counted() -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    instance.fail_times = 10
    instance.error = DomainError("card_declined", "Declined.", 402)
    for _ in range(10):
        with pytest.raises(DomainError) as caught:
            providers.get("echo").echo(text="x")
        assert caught.value.code == "card_declined"
    instance.fail_times = 0
    assert providers.get("echo").echo(text="still closed")["echo"] == "still closed"


@pytest.mark.parametrize("error", [TimeoutError("t"), ConnectionError("c")])
def test_plat_f09_counted_exceptions(error: Exception) -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    instance.error = error
    instance.fail_times = 5
    for _ in range(5):
        with pytest.raises(type(error)):
            providers.get("echo").echo(text="x")
    with pytest.raises(ProviderUnavailable):
        providers.get("echo").echo(text="x")


@pytest.mark.urls(TEST_URLS)
def test_plat_f09_t09_error_envelope(client: Client) -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    open_breaker(instance)
    response = client.get("/api/v1/test/provider-echo")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "provider_unavailable"
    assert error["details"]["provider"] == "echo" and 1 <= error["details"]["retry_after"] <= 30
    assert error["request_id"]


def test_plat_f09_t10_timeouts() -> None:
    with providers.http_client("echo") as client:
        assert client.timeout == pytest.importorskip("httpx").Timeout(10.0)
        assert client.headers["User-Agent"] == "CrowdRaise/1.0"
    assert providers.context("echo").timeout_s == 10.0
    with testing.registered("llm_like", interface=EchoProvider, real=None, fake=FakeEchoProvider, timeout_s=120):
        assert providers.context("llm_like").timeout_s == 120
        with providers.http_client("llm_like") as client:
            assert client.timeout.read == 120


def test_plat_f09_t11_duplicate_registration() -> None:
    with pytest.raises(ValueError, match="already registered"):
        providers.register("echo", interface=EchoProvider, real=None, fake=FakeEchoProvider)


@pytest.mark.django_db
def test_plat_f09_t12_config_reflects_modes(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    assert client.get("/api/v1/config").json()["provider_modes"]["echo"] == "fake"
    monkeypatch.setenv("PROVIDER_ECHO", "real")
    assert client.get("/api/v1/config").json()["provider_modes"] == {
        "echo": "real",
        "llm": "fake",
        "embeddings": "fake",
        "email": "fake",
        "malware_scan": "fake",
        "push": "fake",
        "identity_check": "fake",
        "accreditation": "fake",
        "oauth_google": "fake",
        "oauth_linkedin": "fake",
        "oauth_atlassian": "fake",
        "oauth_notion": "fake",
        "mcp_jira": "fake",
        "mcp_notion": "fake",
        "poc_runtime": "fake",
        "poc_containers": "fake",
        "payments": "fake",
    }


@pytest.mark.django_db
def test_plat_f09_t13_readiness_unaffected(client: Client) -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    open_breaker(instance)
    assert client.get("/health/ready").status_code == 200


def test_plat_f09_t14_call_log(json_logs: list[dict[str, Any]]) -> None:
    providers.get("echo").echo(text="x")
    lines = [r for r in json_logs if r.get("event") == "provider.call"]
    assert len(lines) == 1
    assert lines[0]["provider"] == "echo" and lines[0]["method"] == "echo" and lines[0]["outcome"] == "ok"
    assert isinstance(lines[0]["duration_ms"], int | float) and lines[0]["duration_ms"] >= 0


def test_plat_f09_log_outcomes(json_logs: list[dict[str, Any]]) -> None:
    instance = providers.get("echo").__wrapped__
    assert isinstance(instance, FakeEchoProvider)
    open_breaker(instance)
    with pytest.raises(ProviderUnavailable):
        providers.get("echo").echo(text="x")
    outcomes = [r["outcome"] for r in json_logs if r.get("event") == "provider.call"]
    assert outcomes == ["error"] * 5 + ["unavailable"]


def test_plat_f09_override_and_reset() -> None:
    stub = FakeEchoProvider()
    with testing.override("echo", stub):
        providers.get("echo").echo(text="a")
        assert stub.calls == [("echo", {"text": "a"})]
    assert providers.get("echo").calls == []  # back to the registered fake
    assert isinstance(RealEchoProvider(), EchoProvider)


def test_plat_f09_invalid_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    from django.core.exceptions import ImproperlyConfigured

    monkeypatch.setenv("PROVIDER_ECHO", "bogus")
    with pytest.raises(ImproperlyConfigured):
        providers.get("echo")


def test_plat_f09_private_attributes_not_proxied() -> None:
    with pytest.raises(AttributeError):
        providers.get("echo")._secret  # noqa: B018
