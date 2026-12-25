"""PLAT-F15 tests (Core side): `rt.publish`, the authorizer registry, `/internal/rt/authorize` and the job pushes."""

import json
import time
from collections.abc import Iterator
from typing import Any
from unittest import mock
from uuid import uuid4

import pytest
import redis
from django.conf import settings
from django.db import transaction
from django.test import Client

from crowdraise import jobs
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.events import testing
from crowdraise.jobs import registry as job_registry
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.platform import rt, service_jwt

pytestmark = pytest.mark.django_db(transaction=True)  # rt.publish fires on commit


@pytest.fixture(autouse=True)
def _clean_authorizers() -> Iterator[None]:
    rt.clear_authorizers()
    yield
    rt.clear_authorizers()


@pytest.fixture(autouse=True)
def _job_kind() -> Iterator[None]:
    saved = dict(job_registry._functions)

    @jobs.register("rt.test")
    def noop(job: Job, **params: Any) -> dict[str, Any]:
        return {}

    yield
    job_registry._functions.clear()
    job_registry._functions.update(saved)


@pytest.fixture
def listener() -> Iterator[Any]:
    """A Redis subscriber on every `rt:*` channel, to see what Core publishes."""
    client = redis.Redis.from_url(str(settings.REDIS_URL))
    pubsub = client.pubsub()
    pubsub.psubscribe("rt:*")
    pubsub.get_message(timeout=1)  # the subscription confirmation

    def messages(wait: float = 0.3) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            item = pubsub.get_message(timeout=0.05)
            if item and item["type"] == "pmessage":
                found.append(json.loads(item["data"]))
        return found

    yield messages
    pubsub.close()
    client.close()


def make_user(status: str = UserStatus.ACTIVE) -> User:
    return User.objects.create_user(f"{uuid4().hex[:8]}@example.com", role=Role.FOUNDER, status=status)


def authorize(user_id: object, channel: str, *, iss: str = "realtime") -> Any:
    token = service_jwt.mint(iss, "core", "system", "rt-test-0001")
    return Client().post(
        "/internal/rt/authorize",
        data=json.dumps({"user_id": str(user_id), "channel": channel}),
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )


def test_plat_f15_t08_authorize_rules() -> None:
    user, other = make_user(), make_user()
    assert authorize(user.pk, f"user:{user.pk}").json() == {"allowed": True}
    assert authorize(user.pk, f"dashboard:{user.pk}").json() == {"allowed": True}
    assert authorize(user.pk, f"user:{other.pk}").json() == {"allowed": False}
    assert authorize(user.pk, f"room:{uuid4()}").json() == {"allowed": False}  # no authorizer registered
    assert authorize(user.pk, "user:not-a-uuid").json() == {"allowed": False}
    assert authorize(uuid4(), f"user:{user.pk}").json() == {"allowed": False}  # unknown user: never a 404
    for status in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
        gone = make_user(status)
        assert authorize(gone.pk, f"user:{gone.pk}").json() == {"allowed": False}


def test_plat_f15_t08b_registered_authorizer() -> None:
    user = make_user()
    room = uuid4()
    rt.register_authorizer("room", lambda user_id, channel: channel == f"room:{room}")
    assert authorize(user.pk, f"room:{room}").json() == {"allowed": True}
    assert authorize(user.pk, f"room:{room}:party:founder").json() == {"allowed": False}
    with pytest.raises(ValueError, match="unknown real-time prefix"):
        rt.register_authorizer("nope", lambda user_id, channel: True)


def test_plat_f15_t09_internal_endpoint_authentication() -> None:
    user = make_user()
    body = json.dumps({"user_id": str(user.pk), "channel": f"user:{user.pk}"})

    def call(headers: dict[str, str]) -> int:
        return (
            Client()
            .post("/internal/rt/authorize", data=body, content_type="application/json", headers=headers)
            .status_code
        )

    assert call({}) == 401
    assert call({"Authorization": "Bearer not-a-jwt"}) == 401
    assert authorize(user.pk, f"user:{user.pk}", iss="core").status_code == 401  # iss core is not an allowed issuer
    assert authorize(user.pk, f"user:{user.pk}", iss="ai").status_code == 403  # only the gateway may ask
    assert authorize(user.pk, f"user:{user.pk}").status_code == 200


def test_plat_f15_t09b_validation() -> None:
    token = service_jwt.mint("realtime", "core", "system", "rt-test-0001")
    response = Client().post(
        "/internal/rt/authorize",
        data=json.dumps({"user_id": "nope"}),
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 400


def test_plat_f15_publish_message_shape(listener: Any) -> None:
    channel = f"user:{uuid4()}"
    rt.publish(channel, "job.progress", {"n": 1})
    [message] = listener()
    assert message["channel"] == channel and message["type"] == "job.progress" and message["data"] == {"n": 1}
    assert message["ts"].endswith("Z") and "T" in message["ts"]
    assert set(message) == {"channel", "type", "data", "ts"}


def test_plat_f15_t13_publish_after_commit(listener: Any) -> None:
    channel = f"user:{uuid4()}"
    with pytest.raises(RuntimeError), transaction.atomic():
        rt.publish(channel, "job.progress", {"n": 1})
        assert listener(0.2) == []  # nothing yet, even before the rollback
        raise RuntimeError("roll back")
    assert listener(0.2) == []
    with transaction.atomic():
        rt.publish(channel, "job.progress", {"n": 2})
        assert listener(0.2) == []
    assert [m["data"] for m in listener()] == [{"n": 2}]


@pytest.mark.parametrize(
    ("channel", "type_", "data"),
    [
        ("user:not-a-uuid", "job.progress", {}),
        ("nope:" + str(uuid4()), "job.progress", {}),
        (f"room:{uuid4()}:party:stranger", "job.progress", {}),
        (f"user:{uuid4()}", "Bad Type", {}),
        (f"user:{uuid4()}", "single", {}),
        (f"user:{uuid4()}", "job.progress", {"blob": "x" * 70_000}),
    ],
)
def test_plat_f15_t14_publish_validation(channel: str, type_: str, data: dict[str, object]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - each case has its own message
        rt.publish(channel, type_, data)


def test_plat_f15_t14b_party_channel_is_valid() -> None:
    rt.publish(f"room:{uuid4()}:party:founder", "message.created", {})


def test_plat_f15_t15_redis_down_is_swallowed(settings: Any, caplog: pytest.LogCaptureFixture) -> None:
    settings.REDIS_URL = "redis://127.0.0.1:1/0"
    with mock.patch.object(rt.logger, "error") as log_error:
        rt.publish(f"user:{uuid4()}", "job.progress", {})
    assert log_error.call_args.args == ("rt.publish_failed",)


def test_plat_f15_t16_job_progress_push(listener: Any) -> None:
    owner = make_user()
    with mock.patch.object(job_services, "_schedule"):
        job = jobs.start("rt.test", owner=owner)
    jobs.progress(job, 40)
    [message] = [m for m in listener() if m["type"] == "job.progress"]
    assert message["channel"] == f"user:{owner.pk}"
    assert message["data"] == {"job_id": str(job.pk), "kind": "rt.test", "status": job.status, "progress_pct": 40}


@pytest.mark.parametrize("final", ["succeeded", "failed"])
def test_plat_f15_t17_job_finished_push(listener: Any, final: str) -> None:
    owner = make_user()
    with mock.patch.object(job_services, "_schedule"):
        job = jobs.start("rt.test", owner=owner)
    job_services._finish(job.pk, status=final, result=None, error=None)
    testing.drain()
    updated = [m for m in listener() if m["type"] == "job.updated"]
    assert [m["data"] for m in updated] == [{"job_id": str(job.pk), "kind": "rt.test", "status": final}]
    assert Job.objects.get(pk=job.pk).status == final
