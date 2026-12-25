"""PLAT-F13 tests: service JWTs, `/internal/` authentication and the AI client (`llm` provider)."""

import base64
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import jwt
import pytest
import time_machine
from django.conf import settings
from django.test import Client

from crowdraise.platform import ai_client, providers, service_jwt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.middleware import request_id_context
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

K1 = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
SUB = "9c1e0000-0000-4000-8000-000000000001"
RID = "core-req-0001"
NOW = "2026-03-01 10:00:00+00:00"
AI_DIR = Path(__file__).resolve().parents[4] / "ai"


@pytest.fixture(autouse=True)
def _restore_keyring() -> Iterator[None]:
    yield
    service_jwt.configure(settings.SERVICE_JWT_KEYS_RAW, settings.SERVICE_JWT_ACTIVE_KID_RAW)


def internal_get(token: str | None) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return Client().get("/internal/ping", headers=headers)


def test_plat_f13_t13_internal_ping_authentication() -> None:
    ok = internal_get(service_jwt.mint("realtime", "core", "system", RID))
    assert ok.status_code == 200 and ok.json() == {"ok": True, "iss": "realtime"}
    assert internal_get(service_jwt.mint("ai", "core", "system", RID)).json() == {"ok": True, "iss": "ai"}
    for bad in (
        service_jwt.mint("core", "core", "system", RID),  # issuer not allowed
        service_jwt.mint("realtime", "ai", "system", RID),  # wrong audience
        "garbage",
        None,
    ):
        response = internal_get(bad)
        assert response.status_code == 401 and response.json()["error"]["code"] == "unauthenticated"
        assert response.json()["error"]["request_id"]
    user_jwt = jwt.encode({"sub": SUB, "exp": int(time.time()) + 60}, "x" * 32, algorithm="HS256")
    assert internal_get(user_jwt).status_code == 401


@pytest.mark.django_db
def test_plat_f13_t13b_public_endpoints_do_not_accept_service_tokens() -> None:
    token = service_jwt.mint("realtime", "core", "system", RID)
    assert Client().get("/api/v1/config", HTTP_AUTHORIZATION=f"Bearer {token}").status_code == 200  # public, ignores it


@pytest.mark.parametrize("kid", ["zz"])
def test_plat_f13_t06_core_unknown_kid(kid: str) -> None:
    now = int(time.time())
    claims = {"iss": "realtime", "aud": "core", "sub": "system", "iat": now, "exp": now + 60, "jti": "j", "rid": RID}
    token = jwt.encode(claims, base64.b64decode(K1), algorithm="HS256", headers={"kid": kid})
    assert internal_get(token).status_code == 401


def test_plat_f13_t01_round_trip_and_expiry() -> None:
    with time_machine.travel(NOW, tick=False) as traveller:
        token = service_jwt.mint("core", "ai", SUB, RID, task="demo", ttl=60)
        claims = service_jwt.verify(token, "ai", {"core"})
        assert (claims.sub, claims.rid, claims.task, claims.exp - claims.iat) == (SUB, RID, "demo", 60)
        traveller.shift(75)
        with pytest.raises(service_jwt.InvalidServiceToken):
            service_jwt.verify(token, "ai", {"core"})


def test_plat_f13_t22_fixed_vector_matches_ai_service() -> None:
    service_jwt.configure(json.dumps({"k1": K1}), "k1")
    with time_machine.travel(NOW, tick=False), patch("uuid.uuid4", return_value="00000000-0000-4000-8000-000000000000"):
        token = service_jwt.mint("core", "ai", "system", "vector-rid-1", task="t", ttl=60)
    ai_tests = (AI_DIR / "tests" / "test_service_auth.py").read_text()
    assert token in ai_tests.replace('"\n    "', "")


def test_plat_f13_t21_copies_are_identical() -> None:
    assert Path(service_jwt.__file__).read_text() == (AI_DIR / "app" / "service_jwt.py").read_text()


# --- AIClient ---


def mocked_client(handler: Any) -> ai_client.HttpAIClient:
    client = ai_client.HttpAIClient()
    client._http = httpx.Client(transport=httpx.MockTransport(handler))
    return client


def test_plat_f13_t15_error_mapping() -> None:
    def answer(status: int, body: Any) -> ai_client.HttpAIClient:
        return mocked_client(lambda request: httpx.Response(status, json=body))

    envelope = {"error": {"code": "validation_error", "message": "Invalid input.", "details": {"fields": {"a": ["x"]}}}}
    with pytest.raises(DomainError) as excinfo:
        answer(400, envelope).post("/v1/x", {})
    assert (excinfo.value.code, excinfo.value.status, excinfo.value.details) == (
        "validation_error",
        400,
        {"fields": {"a": ["x"]}},
    )
    with pytest.raises(ProviderError):  # 5xx is an outage: it feeds the circuit breaker
        answer(500, {"error": {"code": "internal_error", "message": "x", "details": {}}}).post("/v1/x", {})
    with pytest.raises(ProviderError):
        answer(502, "<html>bad gateway</html>").post("/v1/x", {})
    assert answer(200, {"a": 1}).post("/v1/x", {}) == {"a": 1}


def test_plat_f13_t15b_request_carries_token_and_request_id() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        seen["url"] = str(request.url)
        return httpx.Response(200, json={})

    with request_id_context(RID):
        mocked_client(handler).post("/v1/x", {"a": 1}, user_id=SUB, task="demo")
    claims = service_jwt.verify(seen["headers"]["authorization"].removeprefix("Bearer "), "ai", {"core"})
    assert (claims.iss, claims.sub, claims.rid, claims.task) == ("core", SUB, RID, "demo")
    assert claims.exp - claims.iat == 120 and seen["headers"]["x-request-id"] == RID
    assert seen["url"] == f"{settings.AI_SERVICE_URL.rstrip('/')}/v1/x"
    with request_id_context(RID):
        mocked_client(handler).post("/v1/x", {})
    anonymous = service_jwt.verify(seen["headers"]["authorization"].removeprefix("Bearer "), "ai", {"core"})
    assert anonymous.sub == "system"


def test_plat_f13_t15c_stream_parses_sse_events() -> None:
    body = 'data: {"n": 1}\n\n: comment\n\ndata: {"n": 2}\n\ndata: [DONE]\n\n'
    client = mocked_client(
        lambda request: httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    assert list(client.stream("/v1/s", {})) == [{"n": 1}, {"n": 2}]
    failing = mocked_client(lambda request: httpx.Response(400, json={"error": {"code": "bad", "message": "m"}}))
    with pytest.raises(DomainError):
        list(failing.stream("/v1/s", {}))


def test_plat_f13_t16_transport_failure_opens_breaker(monkeypatch: pytest.MonkeyPatch, settings: Any) -> None:
    monkeypatch.setenv("PROVIDER_LLM", "real")
    settings.AI_SERVICE_URL = "http://127.0.0.1:1"
    llm = providers.get("llm")
    for _ in range(5):
        with pytest.raises(ProviderError):
            llm.post("/v1/whoami", {})
    with pytest.raises(ProviderUnavailable) as excinfo:
        llm.post("/v1/whoami", {})
    assert excinfo.value.status == 503 and excinfo.value.details["provider"] == "llm"


def test_plat_f13_t17_fake_client() -> None:
    llm = providers.get("llm")
    llm.script("/v1/x", {"a": 1})
    assert llm.post("/v1/x", {"q": 1}, user_id=SUB, task="t") == {"a": 1}
    assert llm.calls == [("post", {"path": "/v1/x", "json": {"q": 1}, "user_id": SUB, "task": "t"})]
    llm.script("/v1/e", DomainError("quota_exceeded", "No quota.", 402))
    with pytest.raises(DomainError):
        llm.post("/v1/e", {})
    llm.script("/v1/s", [{"n": 1}, {"n": 2}])
    assert list(llm.stream("/v1/s", {})) == [{"n": 1}, {"n": 2}]
    with pytest.raises(ProviderError):
        llm.post("/v1/unscripted", {})
    assert providers.modes()["llm"] == "fake"


def test_plat_f13_t14_http_client_end_to_end(
    live_ai_service: str, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    monkeypatch.setenv("PROVIDER_LLM", "real")
    settings.AI_SERVICE_URL = live_ai_service
    llm = providers.get("llm")
    with request_id_context(RID):
        answer = llm.post("/v1/context", {"token_budget": 77}, user_id=SUB, task="demo")
        assert answer == {"user_id": SUB, "request_id": RID, "task": "demo", "token_budget": 77}
        with pytest.raises(DomainError) as excinfo:
            llm.post("/v1/nope", {})
    assert excinfo.value.code == "not_found" and excinfo.value.status == 404
    token = service_jwt.mint("core", "ai", SUB, RID, task="demo")
    whoami = httpx.get(f"{live_ai_service}/v1/whoami", headers={"Authorization": f"Bearer {token}"})
    assert whoami.json() == {"iss": "core", "sub": SUB, "rid": RID, "task": "demo"}
