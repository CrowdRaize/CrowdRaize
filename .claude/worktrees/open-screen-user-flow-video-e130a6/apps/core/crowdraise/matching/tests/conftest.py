# mypy: ignore-errors
"""Shared pytest fixtures for MATCH tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import pytest
import time_machine
from rest_framework.test import APIClient

from crowdraise import matching
from crowdraise.accounts.models import Role, User
from crowdraise.events.testing import drain as events_drain
from crowdraise.matching.constants import FORBIDDEN_WORDING
from crowdraise.notifications.models import Notification
from crowdraise.platform import providers

from .factories import make_investor, make_startup, make_user


def assert_no_forbidden_wording(text: str) -> None:
    lowered = text.lower()
    for term in FORBIDDEN_WORDING:
        assert term not in lowered, f"Forbidden term {term!r} found in {text!r}"


def collect_strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        out: list[str] = []
        for v in obj.values():
            out.extend(collect_strings(v))
        return out
    if isinstance(obj, list | tuple):
        out = []
        for item in obj:
            out.extend(collect_strings(item))
        return out
    return []


@pytest.fixture
def investor():
    def _make(prefs: dict[str, Any] | None = ..., **kw: Any) -> User:
        if prefs is ...:
            return make_investor({}, **kw)
        return make_investor(prefs, **kw)

    return _make


@pytest.fixture
def founder(db):
    return make_user(Role.FOUNDER)


@pytest.fixture
def engineer(db):
    return make_user(Role.ENGINEER)


@pytest.fixture
def admin(db):
    return make_user(Role.ADMIN)


@pytest.fixture
def startup(db, founder):
    def _make(**kw: Any):
        owner = kw.pop("owner", founder)
        return make_startup(owner=owner, **kw)

    return _make


@pytest.fixture
def api():
    def _client(user: User | None = None) -> APIClient:
        client = APIClient(HTTP_HOST="localhost")
        if user is not None:
            client.force_authenticate(user=user)
        return client

    return _client


@pytest.fixture
def drain():
    return events_drain


@pytest.fixture
def fake_email():
    return providers.get("email")


@pytest.fixture
def notifications_for():
    def _list(user: User):
        return list(Notification.objects.filter(user=user).order_by("created_at"))

    return _list


@pytest.fixture
def engagement():
    @contextmanager
    def _ctx(state_map: dict[UUID, str] | Any) -> Iterator[None]:
        old = list(matching._providers)

        def _provider(_inv: Any, ids: list[UUID]) -> dict[UUID, str]:
            if callable(state_map):
                return state_map(_inv, ids)
            return {sid: state_map.get(sid, "none") for sid in ids}

        matching._providers[:] = [_provider]
        try:
            yield
        finally:
            matching._providers[:] = old

    return _ctx


@pytest.fixture
def freeze():
    return time_machine.travel
