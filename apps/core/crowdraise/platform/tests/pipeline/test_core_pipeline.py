"""PLAT pipeline P01, P02, P05, P06, P12, P15 to P20 and P07: Core behaviour across features, with real Postgres,
Redis, MinIO and ClamAV and the AI service and gateway as separate processes."""

import io
import json
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import httpx
import pytest
from django.conf import settings as django_settings
from django.core.management import call_command
from django.db import connection
from django.test import Client
from pytest_django import Settings as SettingsWrapper
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.audit.tasks import verify_chain_daily
from crowdraise.auth.models import AdminProfile
from crowdraise.auth.tests.factories import force_mfa
from crowdraise.events import testing
from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.files.models import Document
from crowdraise.files.scanners import EICAR
from crowdraise.files.tasks import scan_document
from crowdraise.platform import ai, ai_quota, crypto, seed, service_jwt
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError
from crowdraise.platform.middleware import request_id_context
from crowdraise.platform.models import IdempotencyRecord
from crowdraise.platform.tests.testapp.models import Secret, Widget

from .conftest import Service, service_env, spawn

pytestmark = pytest.mark.django_db

URLS = pytest.mark.urls("crowdraise.platform.tests.pipeline.urls")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
REASON = "Pipeline check"


def envelope_ok(response: Any, code: str | None = None) -> dict[str, Any]:
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message", "details", "request_id"}
    assert isinstance(body["error"]["details"], dict)
    assert body["error"]["request_id"] and response["X-Request-ID"] == body["error"]["request_id"]
    if code:
        assert body["error"]["code"] == code
    error: dict[str, Any] = body["error"]
    return error


# --- P01 -----------------------------------------------------------------------------------------------------------


def test_p01_stack_readiness(ai_service: Service, gateway: Service, client: Client, settings: SettingsWrapper) -> None:
    good_redis = str(settings.REDIS_URL)
    assert client.get("/health/ready").json() == {"status": "ok", "checks": {"postgres": "ok", "redis": "ok"}}
    assert httpx.get(f"{ai_service.url}/health/ready", timeout=5).status_code == 200
    assert httpx.get(f"{gateway.url}/health/ready", timeout=5).status_code == 200
    # With Redis unreachable, Core and a gateway started against the same dead address both turn 503 (the shared dev
    # Redis is left running on purpose).
    settings.REDIS_URL = "redis://127.0.0.1:1/0"
    assert client.get("/health/ready").status_code == 503
    settings.REDIS_URL = good_redis
    assert client.get("/health/ready").status_code == 200  # and back
    env = {**service_env(), "REDIS_URL": "redis://127.0.0.1:1/0"}
    with spawn("realtime", env, gateway.log.with_name("gateway-no-redis.log"), "gateway") as dead:
        assert httpx.get(f"{dead.url}/health/ready", timeout=5).status_code == 503
        assert httpx.get(f"{dead.url}/health/live", timeout=5).status_code == 200


# --- P02 -----------------------------------------------------------------------------------------------------------


@URLS
def test_p02_core_error_envelope() -> None:
    api = APIClient(raise_request_exception=False)
    seen = {
        400: api.post("/api/v1/test/validate", {}, format="json"),
        401: api.get("/api/v1/test/unauthenticated"),
        404: api.get("/api/v1/does-not-exist"),
        409: api.get("/api/v1/test/domain-error"),
        429: api.get("/api/v1/test/throttled"),
        500: api.get("/api/v1/test/boom"),
    }
    for status, response in seen.items():
        assert response.status_code == status
        envelope_ok(response)
    assert seen[400].json()["error"]["code"] == "validation_error" and "fields" in seen[400].json()["error"]["details"]
    assert seen[401].json()["error"]["code"] == "unauthenticated"
    assert seen[409].json()["error"] == {**seen[409].json()["error"], "code": "thing_locked", "details": {"a": 1}}
    assert seen[429]["Retry-After"] == "7" and seen[429].json()["error"]["details"]["retry_after"] == 7
    assert seen[500].json()["error"]["code"] == "internal_error" and "boom" not in seen[500].content.decode()


def test_p02_ai_service_error_envelope(ai_service: Service) -> None:
    def service_token() -> str:
        return service_jwt.mint("core", "ai", "core", str(uuid4()))

    unauthenticated = httpx.post(f"{ai_service.url}/v1/llm/complete", json={}, timeout=5)
    invalid = httpx.post(
        f"{ai_service.url}/v1/llm/complete",
        json={"task": 5},
        headers={"Authorization": f"Bearer {service_token()}", "X-Request-ID": "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"},
        timeout=5,
    )
    missing = httpx.get(f"{ai_service.url}/v1/nothing-here", timeout=5)
    for response, status in ((unauthenticated, 401), (invalid, 400), (missing, 404)):
        assert response.status_code == status, response.text
        error = response.json()["error"]
        assert set(error) == {"code", "message", "details", "request_id"} and error["request_id"]
    assert invalid.json()["error"]["code"] == "validation_error"
    assert invalid.json()["error"]["request_id"] == "6f1c2a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"  # the caller's id comes back


def test_p02_request_id_reaches_the_ai_service(
    ai_service: Service, settings: SettingsWrapper, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROVIDER_LLM", "real")
    settings.AI_SERVICE_URL = ai_service.url
    with request_id_context("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"):
        ai.complete("platform_echo", "platform_echo", "v1", user=None, input={"topic": "t"})
    assert "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d" in ai_service.log.read_text()


# --- P05, P06 -------------------------------------------------------------------------------------------------------


@URLS
def test_p05_idempotent_money_endpoint() -> None:
    user = User.objects.create_user("payer@example.com", role=Role.FOUNDER)
    api = APIClient()
    api.force_authenticate(user)
    first = api.post("/api/v1/test/money", {"amount_minor": 500}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    second = api.post("/api/v1/test/money", {"amount_minor": 500}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert first.status_code == second.status_code == 201 and first.json() == second.json()
    assert second["Idempotent-Replayed"] == "true" and "Idempotent-Replayed" not in first
    assert AuditLog.objects.filter(action="pipeline.money_moved").count() == 1
    assert OutboxEvent.objects.filter(type="pipeline.money_moved").count() == 1
    mismatch = api.post("/api/v1/test/money", {"amount_minor": 999}, format="json", HTTP_IDEMPOTENCY_KEY="k-1")
    assert mismatch.status_code == 422
    envelope_ok(mismatch, "idempotency_key_mismatch")
    assert AuditLog.objects.filter(action="pipeline.money_moved").count() == 1  # still one side effect
    assert IdempotencyRecord.objects.filter(key="k-1").count() == 1
    assert api.post("/api/v1/test/money", {"amount_minor": 1}, format="json").status_code == 400  # key is required


@URLS
def test_p06_optimistic_concurrency() -> None:
    widget = Widget.objects.create(name="w")
    api = APIClient()
    url = f"/api/v1/test/widgets/{widget.pk}"
    first = api.patch(url, {"name": "a", "version": widget.version}, format="json")
    second = api.patch(url, {"name": "b", "version": widget.version}, format="json")  # the same, now stale, version
    assert first.status_code == 200 and first.json()["version"] == widget.version + 1
    assert second.status_code == 409
    envelope_ok(second, "version_conflict")
    widget.refresh_from_db()
    assert widget.name == "a"


# --- P07 -----------------------------------------------------------------------------------------------------------


def _need(name: str, host: str, port: int) -> None:
    try:
        socket.create_connection((host, port), timeout=2).close()
    except OSError:
        pytest.fail(f"{name} is not reachable at {host}:{port}; start it with `make up`")


def _upload(
    api: APIClient, data: bytes, *, kind: str = "cv", filename: str = "cv.pdf", mime: str = "application/pdf"
) -> str:
    response = api.post(
        "/api/v1/files/presign", {"kind": kind, "filename": filename, "size": len(data), "mime": mime}, format="json"
    )
    assert response.status_code == 201, response.content
    body = response.json()
    sent = httpx.post(body["upload_url"], data=body["fields"], files={"file": ("x", data, mime)}, timeout=30)
    assert sent.status_code in (200, 204), sent.text
    return str(body["document_id"])


def test_p07_upload_scan_download_with_real_clamav(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any
) -> None:
    _need("ClamAV", django_settings.CLAMAV_HOST, int(django_settings.CLAMAV_PORT))
    host = django_settings.S3_ENDPOINT_URL.split("//")[-1]
    _need("MinIO", host.split(":")[0], int(host.split(":")[1]))
    monkeypatch.setenv("PROVIDER_MALWARE_SCAN", "real")
    user = User.objects.create_user("uploader@example.com", role=Role.FOUNDER)
    api = APIClient()
    api.force_authenticate(user)

    clean_id = _upload(api, PDF)
    with django_capture_on_commit_callbacks(execute=False):
        assert api.post(f"/api/v1/files/{clean_id}/complete").status_code == 200
    assert scan_document.apply(args=(clean_id,)).successful()
    clean = Document.objects.get(pk=clean_id)
    assert clean.scan_status == "clean"
    download = api.get(f"/api/v1/files/{clean_id}/download")
    assert download.status_code == 200
    assert httpx.get(download.json()["url"], timeout=30).content == PDF

    bad_id = _upload(
        api, EICAR, kind="kb_source", filename="notes.txt", mime="text/plain"
    )  # ClamAV matches EICAR as the whole file
    with django_capture_on_commit_callbacks(execute=False):
        assert api.post(f"/api/v1/files/{bad_id}/complete").status_code == 200
    assert scan_document.apply(args=(bad_id,)).successful()
    infected = Document.objects.get(pk=bad_id)
    assert infected.scan_status == "infected" and s3.head_size(infected.s3_key) is None  # object removed
    refused = api.get(f"/api/v1/files/{bad_id}/download")
    assert refused.status_code == 409
    assert OutboxEvent.objects.filter(type="document.infected").count() == 1


# --- P12 -----------------------------------------------------------------------------------------------------------


def test_p12_launch_gate(client: Client) -> None:
    admin = User.objects.create_user("gate-admin@example.com", role=Role.ADMIN)
    with pytest.raises(DomainError) as blocked:
        platform_settings.set("HELD_PAYMENTS_ENABLED", True, actor=admin, reason=REASON)
    assert (blocked.value.code, blocked.value.status) == ("launch_gate_not_met", 422)
    platform_settings.set_many(
        {
            "stripe_approval_ref": "Stripe email 2027-03-01 #4411",
            "counsel_opinion_ref": "Opinion letter 2027-03-05",
            "HELD_PAYMENTS_ENABLED": True,
        },
        actor=admin,
        reason="Pilot go-live after approvals",
    )
    entries = AuditLog.objects.filter(action="settings.changed", target_id="HELD_PAYMENTS_ENABLED")
    [entry] = entries
    assert entry.data["reason"] == "Pilot go-live after approvals" and entry.data["before"] and entry.data["after"]
    assert client.get("/api/v1/config").json()["features"]["held_payments_enabled"] is True


# --- P15 -----------------------------------------------------------------------------------------------------------


@URLS
def test_p15_rate_limits_and_ai_quota(settings: SettingsWrapper) -> None:
    api = APIClient()
    codes = [api.generic("GET", "/api/v1/test/throttle/auth", REMOTE_ADDR="9.9.9.9").status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]
    limited = api.generic("GET", "/api/v1/test/throttle/auth", REMOTE_ADDR="9.9.9.9")
    assert int(limited["Retry-After"]) > 0
    assert envelope_ok(limited, "rate_limited")["details"]["retry_after"] > 0

    settings.AI_DAILY_TOKEN_QUOTA = 50
    user = User.objects.create_user("quota@example.com", role=Role.FOUNDER)
    ai_quota.charge(user.id, 50)
    with pytest.raises(DomainError) as exceeded:
        ai.complete("platform_echo", "platform_echo", "v1", user=user, input={"topic": "t"})
    assert (exceeded.value.code, exceeded.value.status) == ("ai_quota_exceeded", 429)
    resets_at = exceeded.value.details["resets_at"]
    assert datetime.fromisoformat(resets_at.replace("Z", "+00:00")) > datetime.now(UTC)


# --- P16 -----------------------------------------------------------------------------------------------------------


def test_p16_encryption_at_rest_and_rotation(settings: SettingsWrapper) -> None:
    key_a, key_b = "QUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUE=", "QkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkJCQkI="
    settings.ENCRYPTION_KEYS, settings.ENCRYPTION_ACTIVE_KID = crypto.load_keyring(json.dumps({"a": key_a}), "a")
    rows = [Secret.objects.create(ssn=f"123-45-678{i}", data={"i": i}) for i in range(3)]  # type: ignore[misc]
    settings.ENCRYPTION_KEYS, settings.ENCRYPTION_ACTIVE_KID = crypto.load_keyring(
        json.dumps({"a": key_a, "b": key_b}), "b"
    )
    for field in ("ssn", "data"):
        call_command("rotate_encryption", model="platform_testapp.Secret", field=field, stdout=io.StringIO())
    with connection.cursor() as cursor:
        cursor.execute("SELECT ssn, data FROM platform_testapp_secret ORDER BY created_at")
        stored = cursor.fetchall()
    assert all(str(ssn).startswith("v1:b:") and str(data).startswith("v1:b:") for ssn, data in stored)
    assert not any("123-45" in str(cell) for row in stored for cell in row)  # nothing readable in the database
    settings.ENCRYPTION_KEYS, settings.ENCRYPTION_ACTIVE_KID = crypto.load_keyring(json.dumps({"b": key_b}), "b")
    assert [Secret.objects.get(pk=r.pk).ssn for r in rows] == ["123-45-6780", "123-45-6781", "123-45-6782"]


# --- P17 -----------------------------------------------------------------------------------------------------------


@contextmanager
def _triggers_off() -> Iterator[None]:
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE audit_auditlog DISABLE TRIGGER USER")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE audit_auditlog ENABLE TRIGGER USER")


def test_p17_tamper_detection(json_logs: list[dict[str, Any]]) -> None:
    for i in range(4):
        audit.record(actor=None, action="pipeline.thing", target_type="thing", target_id=i, data={"n": i})
    admin = User.objects.create_user("auditor@example.com", role=Role.ADMIN, status=UserStatus.ACTIVE, is_staff=True)
    AdminProfile.objects.create(user=admin, permissions=["audit"])
    api = APIClient()
    force_mfa(api, admin)
    assert api.get("/api/v1/admin/audit/verify").json() == {"valid": True, "checked": 4, "first_invalid_seq": None}
    with _triggers_off(), connection.cursor() as cursor:
        cursor.execute("UPDATE audit_auditlog SET data = '{}'::jsonb WHERE seq = 3")
    report = api.get("/api/v1/admin/audit/verify").json()
    assert report["valid"] is False and report["first_invalid_seq"] == 3
    assert not verify_chain_daily().valid
    assert any(line["event"] == "audit.chain_invalid" and line["level"] == "error" for line in json_logs)
    with _triggers_off(), connection.cursor() as cursor:  # put the row back so later tests start from a valid chain
        cursor.execute("DELETE FROM audit_auditlog")


# --- P18 -----------------------------------------------------------------------------------------------------------


def test_p18_seed_is_idempotent(settings: SettingsWrapper) -> None:
    settings.ALLOW_SEED = True
    seed.discover()
    call_command("seed", "--profile", "test", stdout=io.StringIO())
    first = dict(User.objects.filter(email__endswith="@demo.crowdraise.app").values_list("email", "pk"))
    out = io.StringIO()
    call_command("seed", "--profile", "test", stdout=out)
    second = dict(User.objects.filter(email__endswith="@demo.crowdraise.app").values_list("email", "pk"))
    assert len(first) == 6 and first == second  # same users, same ids, nothing duplicated
    assert "created 0, existing 6" in out.getvalue()


# --- P19 -----------------------------------------------------------------------------------------------------------

PLAT_ENDPOINTS = {
    ("/api/v1/config", "get"),
    ("/api/v1/jobs/{job_id}", "get"),
    ("/api/v1/jobs/{job_id}/retry", "post"),
    ("/api/v1/files/presign", "post"),
    ("/api/v1/files/{document_id}/complete", "post"),
    ("/api/v1/files/{document_id}", "get"),
    ("/api/v1/files/{document_id}/download", "get"),
    ("/api/v1/notifications", "get"),
    ("/api/v1/notifications/unread-count", "get"),
    ("/api/v1/notifications/{notification_id}/read", "post"),
    ("/api/v1/notifications/read-all", "post"),
    ("/api/v1/notifications/preferences", "get"),
    ("/api/v1/notifications/preferences", "put"),
    ("/api/v1/admin/audit", "get"),
    ("/api/v1/admin/audit/verify", "get"),
    ("/api/v1/admin/audit/export", "get"),
}


def test_p19_openapi_contract(client: Client) -> None:
    schema = client.get("/api/v1/schema?format=json").json()
    paths = schema["paths"]
    missing = {(p, m) for p, m in PLAT_ENDPOINTS if m not in paths.get(p, {})}
    assert not missing, f"endpoints missing from the schema: {sorted(missing)}"
    for path, method in PLAT_ENDPOINTS:
        operation = paths[path][method]
        assert operation.get("operationId") and operation.get("responses")
        for status_range in ("4XX", "5XX"):
            ref = operation["responses"][status_range]["content"]["application/json"]["schema"]["$ref"]
            assert ref == "#/components/schemas/ErrorEnvelope"
        success = [c for c in operation["responses"] if c.startswith("2")]
        assert success, (path, method)
    assert "ErrorEnvelope" in schema["components"]["schemas"]
    config = schema["components"]["schemas"]["Config"]["properties"]
    assert {"payment_provider", "support_email", "features", "texts"} <= set(config)


# --- P20 -----------------------------------------------------------------------------------------------------------


def test_p20_no_personal_data_in_audit_or_events(settings: SettingsWrapper) -> None:
    admin = User.objects.create_user("pii-admin@example.com", role=Role.ADMIN, full_name="Pat Q. Example")
    platform_settings.set("CHARGING_ENABLED", False, actor=admin, reason=REASON)
    platform_settings.set("accreditation_valid_days", 91, actor=admin, reason=REASON)
    audit.record(actor=admin, action="pipeline.touch", target_type="user", target_id=admin.pk, data={"role": "admin"})
    settings.ALLOW_SEED = True
    seed.discover()
    call_command("seed", "--profile", "test", stdout=io.StringIO())
    testing.drain()
    names = ("Pat Q. Example", "Demo Founder One", "pii-admin@example.com", "founder1@demo.crowdraise.app")
    rows = list(AuditLog.objects.all()) + list(OutboxEvent.objects.all())
    assert rows
    for row in rows:
        payload = {k: getattr(row, k) for k in ("data", "before", "after") if hasattr(row, k)}
        if isinstance(row, OutboxEvent):
            payload = {"payload": row.payload}
        assert_no_pii(payload)
        text = json.dumps(payload, default=str)
        assert not any(name in text for name in names), (row, text)
