"""Fixtures for the PLAT full-pipeline tests (plat.module.prompt.md section 4).

Real parts: Postgres, Redis, MinIO and ClamAV (the Compose services), the AI service and the real-time gateway as
separate uvicorn processes in their own virtualenvs, and Core itself behind pytest-django's `live_server`. Providers are
fake. Anything missing fails loudly; nothing here skips."""

import json
import os
import socket
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from socketserver import ThreadingMixIn
from subprocess import DEVNULL, Popen
from threading import Thread
from typing import Any
from uuid import UUID, uuid4
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import httpx
import jwt
import pytest
import redis
from django.conf import settings
from django.core.handlers.wsgi import WSGIHandler
from django.db import connections
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import ClientConnection
from websockets.sync.client import connect as _connect

from crowdraise.accounts.models import Role, User

APPS = Path(__file__).resolve().parents[5]  # apps/
WEB_ORIGIN = "https://app.example.com"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_live(base: str, process: Popen[bytes], name: str) -> None:
    for _ in range(150):
        if process.poll() is not None:
            pytest.fail(f"the {name} process exited early (code {process.returncode})")
        try:
            if httpx.get(f"{base}/health/live", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.1)
    pytest.fail(f"the {name} did not start")


@dataclass
class Service:
    url: str
    log: Path


@contextmanager
def spawn(app_dir: str, env: dict[str, str], log: Path, name: str) -> Iterator[Service]:
    python = APPS / app_dir / ".venv" / "bin" / "python"
    if not python.exists():
        pytest.fail(f"{name} virtualenv missing: run 'uv sync' in apps/{app_dir} first")
    port = free_port()
    with log.open("wb") as sink:
        process = Popen(  # noqa: S603
            [
                str(python),
                "-m",
                "uvicorn",
                "--factory",
                "app.main:create_app",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=APPS / app_dir,
            env={**os.environ, **env},
            stdout=sink,
            stderr=sink,
            stdin=DEVNULL,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            _wait_live(base, process, name)
            yield Service(base, log)
        finally:
            process.terminate()
            process.wait(timeout=10)


def service_env() -> dict[str, str]:
    return {
        "SERVICE_JWT_KEYS": settings.SERVICE_JWT_KEYS_RAW,
        "SERVICE_JWT_ACTIVE_KID": settings.SERVICE_JWT_ACTIVE_KID_RAW,
        "LOG_LEVEL": "INFO",
        "REDIS_URL": str(settings.REDIS_URL),
    }


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


@dataclass
class CoreServer:
    url: str


@pytest.fixture
def core_server(transactional_db: None) -> Iterator[CoreServer]:
    """Core's own WSGI app on a random port, in a thread, against the test database (the tests commit for real).
    Django's `live_server` is not used: its static-files wrapper fails on this stack."""
    server = make_server("127.0.0.1", 0, WSGIHandler(), server_class=_ThreadingServer, handler_class=_QuietHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield CoreServer(f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        connections.close_all()


@pytest.fixture
def ai_service(tmp_path: Path) -> Iterator[Service]:
    with spawn("ai", service_env(), tmp_path / "ai.log", "AI service") as service:
        yield service


@pytest.fixture
def gateway(core_server: CoreServer, tmp_path: Path) -> Iterator[Service]:
    env = {
        **service_env(),
        "CORE_INTERNAL_URL": core_server.url,
        "RT_ALLOWED_ORIGINS": WEB_ORIGIN,
        "JWT_SIGNING_KEY": settings.JWT_SIGNING_KEY,
    }
    with spawn("realtime", env, tmp_path / "gateway.log", "real-time gateway") as service:
        yield service


def user_token(user_id: UUID | str, *, ttl: int = 300) -> str:
    now = int(time.time())
    claims = {
        "sub": str(user_id),
        "jti": str(uuid4()),
        "tv": 0,
        "fam": str(uuid4()),
        "typ": "access",
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


class Socket:
    """A WebSocket client for the gateway. The server accepts first and closes with a code when it refuses, so a refused
    connection shows up as `close_code` after `connect`."""

    def __init__(self, base: str, channel: str, token: str, origin: str = WEB_ORIGIN) -> None:
        self.channel = channel
        connect: Any = _connect  # the stubs do not list every keyword
        manager: Any = connect(
            f"ws{base.removeprefix('http')}/ws/{channel}",
            subprotocols=["bearer", token],
            origin=origin,
            open_timeout=5,
            proxy=None,
        )
        self.connection: ClientConnection = manager.__enter__()
        self.close_code: int | None = None

    def wait_subscribed(self, timeout: float = 5.0) -> None:
        """Block until the gateway is subscribed to this channel on Redis (it accepts the socket before it is)."""
        client = redis.Redis.from_url(str(settings.REDIS_URL))
        # On `user:<id>` the gateway's revocation listener (AUTH-F08) subscribes too; the socket is the next one.
        wanted = 2 if self.channel.startswith("user:") else 1
        try:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                counts = dict(client.pubsub_numsub(f"rt:{self.channel}"))
                if counts.get(f"rt:{self.channel}".encode(), 0) >= wanted:
                    return
                time.sleep(0.05)
        finally:
            client.close()
        pytest.fail(f"the gateway never subscribed to {self.channel}")

    def receive(self, timeout: float = 5.0) -> dict[str, Any] | None:
        """The next message, or `None` when the server closed the socket (see `close_code`) or nothing came in time."""
        try:
            raw = self.connection.recv(timeout=timeout)
        except ConnectionClosed as closed:
            self.close_code = closed.rcvd.code if closed.rcvd else None
            return None
        except TimeoutError:
            return None
        message: dict[str, Any] = json.loads(raw)
        return message

    def messages_until(self, wanted: Callable[[dict[str, Any]], bool], timeout: float = 5.0) -> list[dict[str, Any]]:
        """Everything received up to and including the first message that satisfies `wanted`."""
        seen: list[dict[str, Any]] = []
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self.receive(timeout=max(0.1, deadline - time.monotonic()))
            if message is None:
                break
            if message.get("type") == "ping":
                continue
            seen.append(message)
            if wanted(message):
                break
        return seen

    def close(self) -> None:
        self.connection.close()


@pytest.fixture
def open_socket() -> Iterator[Callable[..., Socket]]:
    opened: list[Socket] = []

    def factory(base: str, channel: str, token: str, origin: str = WEB_ORIGIN, wait: bool = False) -> Socket:
        sock = Socket(base, channel, token, origin)
        if wait:
            sock.wait_subscribed()
        opened.append(sock)
        return sock

    yield factory
    for sock in opened:
        sock.close()


@pytest.fixture
def user() -> User:
    return User.objects.create_user("pipeline-user@example.com", role=Role.FOUNDER)


@pytest.fixture
def other_user() -> User:
    return User.objects.create_user("pipeline-other@example.com", role=Role.INVESTOR)
