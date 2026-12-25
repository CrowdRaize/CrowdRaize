from collections.abc import Iterator
from typing import Any

import pytest

from crowdraise import jobs
from crowdraise.accounts.models import Role, User
from crowdraise.jobs import registry
from crowdraise.jobs.models import Job
from crowdraise.platform.errors import DomainError

CALLS: dict[str, int] = {}


@pytest.fixture(autouse=True)
def test_kinds() -> Iterator[None]:
    """Register the four test kinds; real kinds registered by apps stay, test kinds vanish afterwards."""
    saved = dict(registry._functions)
    CALLS.clear()

    @jobs.register("test.ok")
    def ok(job: Job, **params: Any) -> dict[str, Any]:
        jobs.progress(job, 40)
        jobs.progress(job, 40)
        jobs.progress(job, 20)  # lower than stored: ignored
        return {"echo": params}

    @jobs.register("test.domain_error")
    def domain_error(job: Job, **params: Any) -> dict[str, Any]:
        raise DomainError("quota_exceeded", "You are out of quota.", 402)

    @jobs.register("test.crash")
    def crash(job: Job, **params: Any) -> dict[str, Any]:
        empty: dict[str, Any] = {}
        empty["missing"]  # raises KeyError("missing")
        return empty

    @jobs.register("test.retryable")
    def retryable(job: Job, **params: Any) -> dict[str, Any]:
        CALLS["n"] = CALLS.get("n", 0) + 1
        if CALLS["n"] <= params.get("fail_times", 2):
            raise jobs.Retryable("upstream busy")
        return {"calls": CALLS["n"]}

    yield
    registry._functions.clear()
    registry._functions.update(saved)


@pytest.fixture
def owner() -> User:
    return User.objects.create_user("owner@example.com", role=Role.FOUNDER)


@pytest.fixture
def other() -> User:
    return User.objects.create_user("other@example.com", role=Role.FOUNDER)
