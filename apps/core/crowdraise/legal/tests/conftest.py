# mypy: ignore-errors
"""Fixtures of the LEGAL tests: a queue instead of the Celery worker, scripted AI answers and one user per role."""

from typing import Any

import pytest
from django.db import transaction

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.events.testing import drain as drain_events
from crowdraise.jobs import services as job_services
from crowdraise.jobs.tasks import run_job
from crowdraise.legal.tests import helpers
from crowdraise.platform import rt


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> helpers.Worker:
    """Jobs wait in `worker.queue` until the test calls `worker.run()`."""
    found = helpers.Worker(drain_events, job_services.run)
    monkeypatch.setattr(run_job, "delay", found.queue.append)
    # A test's own transaction never commits, so `on_commit` hooks would never run. They only fill the queue.
    monkeypatch.setattr(transaction, "on_commit", lambda fn, using=None, robust=False: fn())
    return found


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch) -> helpers.Script:
    return helpers.Script(monkeypatch)


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, dict[str, Any]]]:
    sent: list[tuple[str, str, dict[str, Any]]] = []
    monkeypatch.setattr(rt, "publish", lambda channel, kind, data: sent.append((channel, kind, data)))
    return sent


@pytest.fixture
def founder(db: Any) -> Any:
    return UserFactory(role=Role.FOUNDER)


@pytest.fixture
def investor(db: Any) -> Any:
    return UserFactory(role=Role.INVESTOR)


@pytest.fixture
def outsider(db: Any) -> Any:
    return UserFactory(role=Role.INVESTOR)


@pytest.fixture
def contracts_admin(db: Any) -> Any:
    return AdminFactory(permissions=["contracts"])


@pytest.fixture
def deal(founder: Any, investor: Any) -> Any:
    return helpers.open_deal(founder, investor)


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> dict[Any, bytes]:
    return helpers.fake_storage(monkeypatch)


@pytest.fixture
def contract(db: Any, files: Any, worker: Any) -> Any:
    from crowdraise.contracts.services import create_from_deal
    from crowdraise.contracts.tests.helpers import agreed_deal

    deal = agreed_deal()
    return create_from_deal(deal, actor=deal.founder)
