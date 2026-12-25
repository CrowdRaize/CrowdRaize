"""PLAT-F02 tests: health, config, error envelope, request id, logging, settings, schema."""

import os
import runpy
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
import structlog
from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError
from django.test import Client
from pytest_django import Settings as SettingsWrapper

from crowdraise.platform import views
from crowdraise.platform.logging import REDACTED, redact

TEST_URLS = "crowdraise.platform.tests.urls"
SETTINGS_FILE = Path(__file__).resolve().parents[3] / "config" / "settings.py"


def _error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details", "request_id"}
    error: dict[str, Any] = body["error"]
    return error


# --- Health ---


def test_plat_f02_t01_liveness(client: Client) -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_plat_f02_t02_readiness_all_ok(client: Client) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"postgres": "ok", "redis": "ok"}}


@pytest.mark.django_db
def test_plat_f02_t03_readiness_redis_down(client: Client, settings: SettingsWrapper) -> None:
    settings.REDIS_URL = "redis://localhost:1/0"  # nothing listens on port 1
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "checks": {"postgres": "ok", "redis": "error"}}


class _BrokenConnection:
    def cursor(self) -> Any:
        raise OperationalError("connection refused")

    def close(self) -> None:
        pass


def test_plat_f02_t04_readiness_db_down(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(views, "connection", _BrokenConnection())
    response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["checks"]["postgres"] == "error"
    assert body["checks"]["redis"] == "ok"


@pytest.mark.django_db
def test_plat_f02_readiness_hung_dependency_bounded(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-functional: /health/ready answers in under 2.5 s even when a dependency hangs."""
    release = threading.Event()

    def hang() -> str:
        release.wait(10)
        return "ok"

    monkeypatch.setattr(views, "_check_redis", hang)
    started = time.monotonic()
    try:
        response = client.get("/health/ready")
    finally:
        release.set()
    assert time.monotonic() - started < 2.5
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgres": "ok", "redis": "error"}


# --- Config ---


@pytest.mark.django_db
def test_plat_f02_t05_config_shape(client: Client) -> None:
    response = client.get("/api/v1/config")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "product_name",
        "api_version",
        "provider_modes",
        "payment_provider",
        "support_email",
        "features",
        "texts",
    }
    assert body["product_name"] == "CrowdRaise"
    assert body["api_version"] == "v1"
    assert body["features"] == {
        "held_payments_enabled": False,
        "legal_drafting_mode": "template_only",
        "charging_enabled": False,
        "upgrade_tier_enabled": False,
        "platform_fee_investor_pct": "1.00",
        "platform_fee_founder_pct": "1.00",
        "accreditation_valid_days": 90,
        "payout_change_hold_hours": 72,
        "dispute_window_days": 14,
        "dispute_response_days": 3,
        "dispute_decision_days": 7,
        "ai_budget_level": "normal",
        "ai_paused_until": None,
        "social_providers": ["google", "linkedin"],
    }  # the public platform settings (F20, lower-cased) and the computed extras (PLAT-DELTA-01)
    assert body["provider_modes"] == {
        "echo": "fake",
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
    }  # test-only demo provider (F09), the AI client (F13), the malware scanner (F12) and social sign-in (AUTH-F06)
    assert body["texts"] == {
        "ai_generated_label": "AI-generated — assistance only, not financial/legal advice",
        "ai_info_disclaimer": "AI output is informational only and is not investment advice.",
        "legal_disclaimer": (
            "This is an informational draft, not legal advice. Review it with a qualified lawyer before signing."
        ),
    }


@pytest.mark.django_db
def test_plat_f02_t06_config_has_no_secrets(client: Client, settings: SettingsWrapper) -> None:
    settings.SECRET_KEY = "s3cr3t-value"
    text = client.get("/api/v1/config").content.decode()
    assert "s3cr3t-value" not in text
    for name in ("DATABASE_URL", "REDIS_URL"):
        value = os.environ.get(name)
        assert value, f"{name} must be set for this test"
        assert value not in text
    assert "localhost" not in text


# --- Error envelope ---


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_t07_validation_error(client: Client) -> None:
    response = client.post("/api/v1/test/validate", {"email": "x"}, content_type="application/json")
    assert response.status_code == 400
    error = _error(response)
    assert error["code"] == "validation_error"
    assert isinstance(error["details"]["fields"]["email"], list)
    assert error["details"]["fields"]["email"]


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_t08_domain_error(client: Client) -> None:
    response = client.get("/api/v1/test/domain-error")
    assert response.status_code == 409
    error = _error(response)
    assert (error["code"], error["message"], error["details"]) == ("thing_locked", "Locked.", {"a": 1})


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_t09_unhandled_exception(client: Client, json_logs: list[dict[str, Any]]) -> None:
    response = client.get("/api/v1/test/boom", headers={"X-Request-ID": "req-t09-abcdef"})
    assert response.status_code == 500
    error = _error(response)
    assert error["code"] == "internal_error"
    assert error["message"] == "An unexpected error occurred."
    body = response.content.decode()
    assert "boom" not in body
    assert "Traceback" not in body
    error_lines = [line for line in json_logs if line["event"] == "unhandled_exception"]
    assert len(error_lines) == 1
    assert error_lines[0]["request_id"] == "req-t09-abcdef"
    assert "boom" in error_lines[0]["exception"]


def test_plat_f02_t10_unknown_api_path(client: Client) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert _error(response)["code"] == "not_found"


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_t16_throttled_mapping(client: Client) -> None:
    response = client.get("/api/v1/test/throttled")
    assert response.status_code == 429
    error = _error(response)
    assert error["code"] == "rate_limited"
    assert error["details"] == {"retry_after": 7}
    assert response["Retry-After"] == "7"


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_unauthenticated_mapping(client: Client) -> None:
    response = client.get("/api/v1/test/unauthenticated")
    assert response.status_code == 401
    assert _error(response)["code"] == "unauthenticated"


@pytest.mark.django_db
def test_plat_f02_method_not_allowed(client: Client) -> None:
    response = client.post("/api/v1/config", {}, content_type="application/json")
    assert response.status_code == 405
    assert _error(response)["code"] == "method_not_allowed"


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_malformed_json(client: Client) -> None:
    response = client.post("/api/v1/test/validate", "{not json", content_type="application/json")
    assert response.status_code == 400
    assert _error(response)["code"] == "malformed_json"


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_unsupported_media_type(client: Client) -> None:
    response = client.post("/api/v1/test/validate", "email=x", content_type="text/plain")
    assert response.status_code == 415
    assert _error(response)["code"] == "unsupported_media_type"


@pytest.mark.urls(TEST_URLS)
def test_plat_f02_no_stack_trace_with_debug(client: Client, settings: SettingsWrapper) -> None:
    """Non-functional: no stack trace in an /api/ body even with DEBUG on (DRF and plain Django views, 404s)."""
    settings.DEBUG = True
    for path in ("/api/v1/test/boom", "/api/v1/test/plain-boom"):
        response = client.get(path)
        assert response.status_code == 500
        assert _error(response)["code"] == "internal_error"
        assert "Traceback" not in response.content.decode()
        assert "boom" not in response.content.decode()
    response = client.get("/api/v1/nope")
    assert response.status_code == 404
    assert _error(response)["code"] == "not_found"


def test_plat_f02_error_contains_request_id(client: Client) -> None:
    response = client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "req-envelope-1"})
    assert _error(response)["request_id"] == "req-envelope-1"


# --- Request id and logging ---


def test_plat_f02_t11_request_id_echo(client: Client, json_logs: list[dict[str, Any]]) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "abcdef12"})
    assert response["X-Request-ID"] == "abcdef12"
    access = [line for line in json_logs if line["event"] == "request"]
    assert len(access) == 1
    line = access[0]
    assert line["request_id"] == "abcdef12"
    assert line["service"] == "core"
    assert line["level"] == "info"
    assert line["path"] == "/health/live"
    assert line["method"] == "GET"
    assert line["status"] == 200
    assert line["user_id"] is None
    assert isinstance(line["duration_ms"], float | int)
    assert "ts" in line


def test_plat_f02_t12_invalid_request_id_replaced(client: Client) -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "<script>"})
    generated = response["X-Request-ID"]
    assert generated != "<script>"
    assert str(uuid.UUID(generated, version=4)) == generated


def test_plat_f02_request_id_generated_when_absent(client: Client) -> None:
    generated = client.get("/health/live")["X-Request-ID"]
    assert str(uuid.UUID(generated, version=4)) == generated


def test_plat_f02_t13_redaction() -> None:
    result = redact({"password": "p", "nested": {"Authorization": "Bearer x", "ok": 1}, "ssn": "123"})
    assert result == {"password": REDACTED, "nested": {"Authorization": REDACTED, "ok": 1}, "ssn": REDACTED}


def test_plat_f02_redaction_markers_and_false_positives() -> None:
    sensitive = {
        "refresh_token": 1,
        "client_secret": 1,
        "Cookie": 1,
        "user_ein": 1,
        "taxTin": 1,
        "id_number": 1,
        "card_last4": 1,
        "ssn_hash": 1,
    }
    assert redact({"items": [sensitive]}) == {"items": [dict.fromkeys(sensitive, REDACTED)]}
    # Short markers only match whole key segments.
    harmless = {"setting": 1, "waiting": 2, "being": 3, "destination": 4}
    assert redact(harmless) == harmless


def test_plat_f02_logs_are_redacted(json_logs: list[dict[str, Any]]) -> None:
    structlog.get_logger("test").info("login_attempt", password="hunter2", attempt=1)
    lines = [line for line in json_logs if line["event"] == "login_attempt"]
    assert lines == [lines[0]]
    assert lines[0]["password"] == REDACTED
    assert lines[0]["attempt"] == 1


# --- Settings ---


def test_plat_f02_t14_missing_secret_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DJANGO_SECRET_KEY", raising=False)
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        runpy.run_path(str(SETTINGS_FILE))


def test_plat_f02_empty_secret_key_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DJANGO_SECRET_KEY", "")
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        runpy.run_path(str(SETTINGS_FILE))


# --- OpenAPI ---


@pytest.mark.django_db
def test_plat_f02_t15_schema_served(client: Client) -> None:
    response = client.get("/api/v1/schema?format=json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["openapi"].startswith("3.")
    assert "ErrorEnvelope" in schema["components"]["schemas"]
    config_get = schema["paths"]["/api/v1/config"]["get"]
    for status_range in ("4XX", "5XX"):
        ref = config_get["responses"][status_range]["content"]["application/json"]["schema"]["$ref"]
        assert ref == "#/components/schemas/ErrorEnvelope"
    assert "/api/v1/schema/docs" not in schema["paths"]


def test_plat_f02_swagger_hidden_without_debug(client: Client) -> None:
    assert client.get("/api/v1/schema/docs").status_code == 404
