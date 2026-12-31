# mypy: ignore-errors
"""Fixtures for the MENT tests: a synchronous worker, scripted AI answers and one user per role."""

from collections.abc import Iterator
from typing import Any

import pytest
from botocore.exceptions import ClientError
from django.db import transaction

from crowdraise.accounts.models import Role
from crowdraise.advisory.tasks import index_source_task
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.events.testing import drain as drain_events
from crowdraise.files import s3
from crowdraise.mentor.tasks import index_kb_document, update_memory
from crowdraise.startups.models import Startup

from . import helpers


class Requeued(Exception):  # noqa: N818 - control flow, like Celery's own `Retry`
    pass


class Worker:
    """Collects the module's Celery tasks. `run()` plays them (and the outbox) until nothing is left."""

    def __init__(self) -> None:
        self.queue: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []
        self.countdowns: list[int] = []

    def run(self, limit: int = 500) -> None:
        for _ in range(limit):
            drain_events()
            if not self.queue:
                return
            self.step()
        raise AssertionError("tasks keep queueing tasks")

    def step(self) -> None:
        task, args, kwargs = self.queue.pop(0)
        try:
            task.run(*args, **kwargs)
        except Requeued:
            return


@pytest.fixture(scope="session", autouse=True)
def _bucket() -> None:
    client = s3._client()
    try:
        client.head_bucket(Bucket=s3.bucket())
    except ClientError:
        client.create_bucket(Bucket=s3.bucket())


@pytest.fixture(autouse=True)
def worker(monkeypatch: pytest.MonkeyPatch) -> Worker:
    found = Worker()

    def patch(task: Any) -> None:
        def delay(*args: Any, **kwargs: Any) -> None:
            found.queue.append((task, args, kwargs))

        monkeypatch.setattr(task, "delay", delay)

    for task in (index_source_task, index_kb_document, update_memory):
        patch(task)

    def retry(args: Any = (), kwargs: Any = None, countdown: int = 0, exc: Any = None) -> Exception:
        found.queue.append((index_kb_document, args, kwargs or {}))
        found.countdowns.append(countdown)
        return Requeued()

    monkeypatch.setattr(index_kb_document, "retry", retry)
    # A test's own transaction never commits, so `on_commit` hooks would never run. They only fill the queue above.
    monkeypatch.setattr(transaction, "on_commit", lambda fn, using=None, robust=False: fn())
    return found


@pytest.fixture(autouse=True)
def ai() -> Iterator[helpers.FakeAI]:
    yield helpers.FakeAI()


@pytest.fixture
def owner(db: Any) -> Any:
    return helpers.founder()


@pytest.fixture
def startup(owner: Any) -> Startup:
    return helpers.make_startup(owner)


@pytest.fixture
def client(owner: Any) -> Any:
    return helpers.api(owner)


@pytest.fixture
def other_founder(db: Any) -> Any:
    return helpers.founder()


@pytest.fixture
def investor(db: Any) -> Any:
    return UserFactory(role=Role.INVESTOR)


@pytest.fixture
def engineer(db: Any) -> Any:
    return UserFactory(role=Role.ENGINEER)


@pytest.fixture
def admin(db: Any) -> Any:
    return helpers.monitoring_admin()


@pytest.fixture
def admin_other(db: Any) -> Any:
    return AdminFactory(permissions=["kyc"])


@pytest.fixture
def admin_client(admin: Any) -> Any:
    return helpers.api(admin)
