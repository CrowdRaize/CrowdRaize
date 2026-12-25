"""PLAT-F15 tests (gateway side): authentication, authorization, relay, heartbeat, expiry, caps, shutdown."""

import json
import secrets
import statistics
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import ws as ws_module
from tests.conftest import ORIGIN, FakeCore, message, user_token

Served = Callable[..., tuple[TestClient, FakeCore]]
Publisher = Callable[[str, str], None]


def connect(
    client: TestClient,
    channel: str,
    token: str | None,
    origin: str | None = ORIGIN,
) -> Any:
    headers = {"Origin": origin} if origin else {}
    return client.websocket_connect(
        f"/ws/{channel}", headers=headers, subprotocols=["bearer", token] if token else ["bearer"]
    )


def close_code(client: TestClient, channel: str, token: str | None, origin: str | None = ORIGIN) -> int:
    with connect(client, channel, token, origin) as socket, pytest.raises(WebSocketDisconnect) as excinfo:
        socket.receive_text()
    return int(excinfo.value.code)


def test_plat_f15_t01_happy_path(served: Served, user_id: UUID, publisher: Publisher) -> None:
    client, core = served()
    channel = f"user:{user_id}"
    with connect(client, channel, user_token(user_id)) as socket:
        assert socket.accepted_subprotocol == "bearer"
        time.sleep(0.3)  # the Redis subscription is made right after the handshake
        publisher(channel, message(channel, 1))
        assert socket.receive_text() == message(channel, 1)  # relayed unchanged
    assert core.calls[0]["body"] == {"user_id": str(user_id), "channel": channel, "tv": 0}  # tv added by AUTH-F08
    assert core.calls[0]["path"] == "/internal/rt/authorize"
    assert core.calls[0]["claims"].iss == "realtime" and core.calls[0]["claims"].aud == "core"


@pytest.mark.parametrize(
    "origin", ["https://evil.example", None, "https://app.example.com/", "HTTPS://APP.EXAMPLE.COM"]
)
def test_plat_f15_t02_bad_origin(served: Served, user_id: UUID, origin: str | None) -> None:
    client, core = served()
    assert close_code(client, f"user:{user_id}", user_token(user_id), origin) == 4403
    assert core.calls == []


def test_plat_f15_t03_missing_token(served: Served, user_id: UUID) -> None:
    client, core = served()
    assert close_code(client, f"user:{user_id}", None) == 4401
    assert core.calls == []


@pytest.mark.parametrize(
    "make_token",
    [
        lambda uid: user_token(uid, ttl=-10),  # expired (T04)
        lambda uid: user_token(uid, typ="refresh"),
        lambda uid: user_token(uid, key=secrets.token_urlsafe(48)),
        lambda uid: "not-a-jwt",
    ],
)
def test_plat_f15_t04_bad_tokens(served: Served, user_id: UUID, make_token: Callable[[UUID], str]) -> None:
    client, core = served()
    assert close_code(client, f"user:{user_id}", make_token(user_id)) == 4401
    assert core.calls == []


@pytest.mark.parametrize("channel", ["user:not-a-uuid", "nope", f"user:{uuid4()}:extra", f"USER:{uuid4()}"])
def test_plat_f15_t05_bad_channel(served: Served, user_id: UUID, channel: str) -> None:
    client, core = served()
    assert close_code(client, channel, user_token(user_id)) == 4400
    assert core.calls == []


def test_plat_f15_t06_not_authorized(served: Served, user_id: UUID) -> None:
    client, core = served()
    core.answer = lambda body: False
    assert close_code(client, f"room:{uuid4()}", user_token(user_id)) == 4403
    assert len(core.calls) == 1


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.ConnectError("down")])
def test_plat_f15_t07_core_down(served: Served, user_id: UUID, failure: Exception) -> None:
    client, core = served()
    core.failure = failure
    assert close_code(client, f"user:{user_id}", user_token(user_id)) == 1013


def test_plat_f15_t07b_core_error_status(served: Served, user_id: UUID) -> None:
    client, core = served()
    client.app.state.core._http._transport = httpx.MockTransport(lambda request: httpx.Response(500))  # type: ignore[attr-defined]
    assert close_code(client, f"user:{user_id}", user_token(user_id)) == 1013


def test_plat_f15_t10_no_pong_closes_4408(served: Served, user_id: UUID) -> None:
    client, _ = served(heartbeat_interval_s=0.1, pong_timeout_s=0.35)
    with connect(client, f"user:{user_id}", user_token(user_id)) as socket:
        first = json.loads(socket.receive_text())
        assert first["type"] == "ping" and first["ts"].endswith("Z")
        with pytest.raises(WebSocketDisconnect) as excinfo:
            while True:
                socket.receive_text()
        assert excinfo.value.code == 4408


def test_plat_f15_t10b_pongs_keep_it_open(served: Served, user_id: UUID) -> None:
    client, _ = served(heartbeat_interval_s=0.1, pong_timeout_s=0.35)
    with connect(client, f"user:{user_id}", user_token(user_id)) as socket:
        pings = 0
        deadline = time.monotonic() + 1.2  # several times the pong timeout
        while time.monotonic() < deadline:
            if json.loads(socket.receive_text())["type"] == "ping":
                pings += 1
                socket.send_text(json.dumps({"type": "pong"}))
        assert pings >= 5


def test_plat_f15_t11_token_expiry_closes_4401(served: Served, user_id: UUID) -> None:
    client, _ = served()
    started = time.monotonic()
    with (
        connect(client, f"user:{user_id}", user_token(user_id, ttl=2)) as socket,
        pytest.raises(WebSocketDisconnect) as excinfo,
    ):
        socket.receive_text()
    assert excinfo.value.code == 4401
    assert 0.5 < time.monotonic() - started < 4


def test_plat_f15_t12_connection_cap(served: Served, user_id: UUID) -> None:
    client, _ = served(rt_max_connections_per_user=2)
    token = user_token(user_id)
    with connect(client, f"user:{user_id}", token), connect(client, f"dashboard:{user_id}", token):
        assert close_code(client, f"user:{user_id}", token) == 4429
    with connect(client, f"user:{user_id}", token):  # a slot is free again
        pass
    other = uuid4()
    with connect(client, f"user:{other}", user_token(other)):  # the cap is per user
        pass


def test_plat_f15_slow_consumer_closes_1013(
    served: Served, user_id: UUID, publisher: Publisher, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def stuck(self: Any) -> None:  # a sender that never drains the queue
        import asyncio

        await asyncio.sleep(3600)

    monkeypatch.setattr(ws_module.Session, "_sender", stuck)
    client, _ = served(send_queue_size=3)
    channel = f"user:{user_id}"
    with connect(client, channel, user_token(user_id)) as socket:
        time.sleep(0.3)
        for n in range(6):
            publisher(channel, message(channel, n))
        with pytest.raises(WebSocketDisconnect) as excinfo:
            socket.receive_text()
        assert excinfo.value.code == 1013


def test_plat_f15_graceful_shutdown_closes_1001() -> None:
    """The lifespan shutdown closes every open socket with 1001 (going away)."""
    import asyncio

    from starlette.websockets import WebSocketState

    from tests.conftest import make_app

    class Socket:
        application_state = WebSocketState.CONNECTED

        def __init__(self) -> None:
            self.closed_with: int | None = None

        async def close(self, code: int) -> None:
            self.closed_with = code

    app, _ = make_app()
    sockets = [Socket(), Socket()]
    app.state.hub.sockets.update(sockets)

    async def shut_down() -> None:
        async with app.router.lifespan_context(app):
            pass  # leaving the context runs the shutdown

    asyncio.run(shut_down())
    assert [s.closed_with for s in sockets] == [1001, 1001]


def test_plat_f15_client_handler_registry(served: Served, user_id: UUID) -> None:
    seen: list[dict[str, object]] = []

    async def handler(claims: Any, channel: str, payload: dict[str, object]) -> None:
        seen.append(payload)

    ws_module.register_client_handler("typing", handler)
    try:
        client, _ = served()
        with connect(client, f"user:{user_id}", user_token(user_id)) as socket:
            socket.send_text(json.dumps({"type": "typing", "x": 1}))
            socket.send_text("not json")
            socket.send_text(json.dumps({"type": "unknown"}))
            time.sleep(0.3)
        assert seen == [{"type": "typing", "x": 1}]
    finally:
        ws_module._client_handlers.pop("typing", None)


def test_plat_f15_t18_latency(served: Served, user_id: UUID, publisher: Publisher) -> None:
    client, _ = served()
    channel = f"user:{user_id}"
    latencies: list[float] = []
    with connect(client, channel, user_token(user_id)) as socket:
        time.sleep(0.3)
        for n in range(100):
            started = time.perf_counter()
            publisher(channel, message(channel, n))
            assert json.loads(socket.receive_text())["data"] == {"n": n}
            latencies.append(time.perf_counter() - started)
    p95 = statistics.quantiles(latencies, n=100)[94]
    print(f"\nPLAT-F15 T18: 100 messages, p50={statistics.median(latencies) * 1000:.1f} ms, p95={p95 * 1000:.1f} ms")
    assert p95 <= 1.0


def test_plat_f15_t19_readiness(served: Served) -> None:
    client, _ = served()
    ok = client.get("/health/ready")
    assert ok.status_code == 200 and ok.json()["checks"] == {"redis": "ok"}
    down, _ = served(redis_url="redis://127.0.0.1:1/0")
    response = down.get("/health/ready")
    assert response.status_code == 503 and response.json()["checks"] == {"redis": "down"}
    assert down.get("/health/live").status_code == 200
