"""PLAT pipeline P03, P04, P08, P13: change -> audit + event -> notification -> live WebSocket push, rollback safety,
job progress pushes and gateway authorization. The gateway runs as its own process; Core runs behind `live_server`."""

from collections.abc import Callable, Iterator
from typing import Any
from unittest import mock

import pytest
from django.db import transaction
from rest_framework.test import APIClient

from crowdraise import events, jobs, notifications
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.audit.models import AuditLog
from crowdraise.events import testing
from crowdraise.events.models import OutboxEvent
from crowdraise.jobs import registry as job_registry
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.notifications import services as notification_services
from crowdraise.notifications import tasks as notification_tasks
from crowdraise.notifications.models import Notification
from crowdraise.platform import providers

from .conftest import WEB_ORIGIN, Service, Socket, user_token

pytestmark = pytest.mark.django_db(transaction=True)

OpenSocket = Callable[..., Socket]


@pytest.fixture(autouse=True)
def _inline_delivery() -> Iterator[None]:
    """Delivery tasks run at once (no broker); push targets start empty."""

    def run(delivery_id: str) -> None:
        for attempt in range(notification_services.MAX_ATTEMPTS):
            try:
                notification_services.deliver(delivery_id, retries_so_far=attempt)
                return
            except notification_services.DeliveryRetry:
                continue

    notification_services.clear_push_targets()
    with mock.patch.object(notification_tasks.send_delivery, "delay", side_effect=run):
        yield
    notification_services.clear_push_targets()


@pytest.fixture(autouse=True)
def _pipeline_job_kinds() -> Iterator[None]:
    saved = dict(job_registry._functions)

    @jobs.register("pipeline.ok")
    def ok(job: Job, **params: Any) -> dict[str, Any]:
        jobs.progress(job, 50)
        return {"done": True}

    @jobs.register("pipeline.flaky")
    def flaky(job: Job, **params: Any) -> dict[str, Any]:
        if Job.objects.get(pk=job.pk).attempts < 2 and not params.get("heal"):
            raise RuntimeError("boom")
        return {"healed": True}

    yield
    job_registry._functions.clear()
    job_registry._functions.update(saved)


def change(user: User, key: str, *, fail: bool = False) -> None:
    """One business change: audit entry, domain event and notification in a single transaction."""
    with transaction.atomic():
        audit.record(actor=user, action="pipeline.changed", target_type="thing", target_id=key, data={"n": 1})
        events.emit("pipeline.changed", {"thing": key}, dedupe_key=f"pipeline.changed:{key}")
        notifications.notify(
            user.pk, "payment.succeeded", body="Your payment arrived.", path="/payments/1", dedupe_key=key
        )
        if fail:
            raise RuntimeError("rolled back")


def test_p03_audit_event_notification_and_live_push(gateway: Service, open_socket: OpenSocket, user: User) -> None:
    socket = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk), wait=True)
    seen: list[str] = []
    events.subscribe("pipeline.changed")(lambda event: seen.append(event.payload["thing"]))
    change(user, "t1")
    testing.drain()

    assert audit.verify().valid and AuditLog.objects.filter(action="pipeline.changed").count() == 1
    assert seen == ["t1"]  # dispatched once
    row = Notification.objects.get(user=user)
    assert (row.type, row.path) == ("payment.succeeded", "/payments/1")
    got = socket.messages_until(lambda m: m["type"] == "notification.created", timeout=3)
    print("GOT", got, Notification.objects.filter(user=user).count(), OutboxEvent.objects.values_list("type", "status"))
    [message] = got
    assert message["channel"] == f"user:{user.pk}" and message["data"]["id"] == str(row.pk)
    assert message["data"]["payload"] == {} and message["ts"]
    sent = [call for _, call in providers.get("email").calls]
    assert len(sent) == 1 and sent[0]["to"] == user.email  # payment.succeeded is mandatory and has an email channel


def test_p04_rollback_leaves_nothing_behind(gateway: Service, open_socket: OpenSocket, user: User) -> None:
    socket = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk), wait=True)
    with pytest.raises(RuntimeError):
        change(user, "t2", fail=True)
    testing.drain()
    assert not AuditLog.objects.filter(action="pipeline.changed").exists()
    assert not OutboxEvent.objects.filter(type="pipeline.changed").exists()
    assert not Notification.objects.filter(user=user).exists()
    assert socket.receive(timeout=1.0) is None and socket.close_code is None  # nothing arrived, socket still open


def test_p08_job_progress_pushes_and_retry(gateway: Service, open_socket: OpenSocket, user: User) -> None:
    socket = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk), wait=True)
    with transaction.atomic():
        job = jobs.start("pipeline.ok", owner=user)
    job_services.run(str(job.pk), 0, 3)
    testing.drain()  # the `job.succeeded` event becomes the `job.updated` push
    pushes = socket.messages_until(lambda m: m["type"] == "job.updated" and m["data"]["status"] == "succeeded")
    kinds = [(m["type"], m["data"].get("progress_pct"), m["data"].get("status")) for m in pushes]
    assert ("job.progress", 50, "running") in kinds
    assert kinds[-1][0] == "job.updated" and kinds[-1][2] == "succeeded"
    job.refresh_from_db()
    assert job.status == "succeeded" and job.progress_pct >= 50
    api = APIClient()
    api.force_authenticate(user)
    assert api.get(f"/api/v1/jobs/{job.pk}").json()["status"] == "succeeded"

    with transaction.atomic():
        failing = jobs.start("pipeline.flaky", owner=user)
    job_services.run(str(failing.pk), 3, 3)  # out of retries: fails
    failing.refresh_from_db()
    assert failing.status == "failed"
    with transaction.atomic():
        retried = job_services.retry(failing)
    assert retried.status == "queued"
    assert api.get(f"/api/v1/jobs/{retried.pk}").json()["status"] == "queued"


def test_p13_gateway_authorization(gateway: Service, open_socket: OpenSocket, user: User, other_user: User) -> None:
    own = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk), wait=True)
    assert own.receive(timeout=0.5) is None and own.close_code is None  # accepted and kept open

    stranger = open_socket(gateway.url, f"user:{other_user.pk}", user_token(user.pk))
    assert stranger.receive() is None and stranger.close_code == 4403

    room = open_socket(gateway.url, "room:00000000-0000-0000-0000-000000000001", user_token(user.pk))
    assert room.receive() is None and room.close_code == 4403  # no authorizer registered for rooms yet

    bad_origin = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk), origin="https://evil.example")
    assert bad_origin.receive() is None and bad_origin.close_code == 4403

    expired = open_socket(gateway.url, f"user:{user.pk}", user_token(user.pk, ttl=-120))
    assert expired.receive() is None and expired.close_code == 4401
    garbage = open_socket(gateway.url, f"user:{user.pk}", "not-a-jwt")
    assert garbage.receive() is None and garbage.close_code == 4401
    assert WEB_ORIGIN
