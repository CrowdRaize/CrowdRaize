import json
import secrets
import time
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import redis
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import service_jwt
from app.config import Settings
from app.main import create_app

K1 = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
SIGNING_KEY = secrets.token_urlsafe(48)  # a fresh key per test run
ORIGIN = "https://app.example.com"
REDIS_URL = "redis://localhost:6379/0"


class FakeCore:
    """Stands in for Core's `/internal/rt/authorize`. `answer` decides; `calls` records what the gateway sent."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.answer: Callable[[dict[str, Any]], bool] = lambda body: True
        self.failure: Exception | None = None
        self.reason: Callable[[dict[str, Any]], str | None] = lambda body: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.failure:
            raise self.failure
        claims = service_jwt.verify(request.headers["Authorization"].removeprefix("Bearer "), "core", {"realtime"})
        body = json.loads(request.content)
        self.calls.append({"path": request.url.path, "body": body, "claims": claims})
        answer: dict[str, Any] = {"allowed": self.answer(body)}
        if (reason := self.reason(body)) is not None:
            answer["reason"] = reason
        return httpx.Response(200, json=answer)


def make_settings(**over: Any) -> Settings:
    values: dict[str, Any] = {
        "redis_url": REDIS_URL,
        "rt_allowed_origins": ORIGIN,
        "jwt_signing_key": SIGNING_KEY,
        "service_jwt_keys": json.dumps({"k1": K1}),
        "service_jwt_active_kid": "k1",
        "core_internal_url": "http://core.test",
    }
    values.update(over)
    return Settings(**values)


def make_app(**over: Any) -> tuple[FastAPI, FakeCore]:
    core = FakeCore()
    return create_app(make_settings(**over), httpx.MockTransport(core)), core


def user_token(
    user_id: UUID, *, ttl: int = 300, typ: str = "access", key: str = SIGNING_KEY, tv: Any = 0, **claims: Any
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "typ": typ,
        "tv": tv,
        "fam": str(uuid4()),
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + ttl,
    }
    payload.update(claims)
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, key, algorithm="HS256")


@pytest.fixture
def user_id() -> UUID:
    return uuid4()


@pytest.fixture
def publisher() -> Iterator[Callable[[str, str], None]]:
    client = redis.Redis.from_url(REDIS_URL)

    def publish(channel: str, text: str) -> None:
        client.publish("rt:" + channel, text)

    yield publish
    client.close()


def message(channel: str, n: int = 0) -> str:
    return json.dumps({"channel": channel, "type": "job.progress", "data": {"n": n}, "ts": "2026-12-02T10:00:01Z"})


@pytest.fixture
def served() -> Iterator[Callable[..., tuple[TestClient, FakeCore]]]:
    """Builds an app and keeps its lifespan open until the test ends."""
    clients: list[TestClient] = []

    def build(**over: Any) -> tuple[TestClient, FakeCore]:
        app, core = make_app(**over)
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client, core

    yield build
    for client in clients:
        client.__exit__(None, None, None)
