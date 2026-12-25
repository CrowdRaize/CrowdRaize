"""PLAT-F08 tests: job lifecycle, polling API, retries, sweeper."""

from datetime import timedelta
from typing import Any
from unittest import mock

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise import jobs
from crowdraise.accounts.models import User
from crowdraise.events import registry as event_registry
from crowdraise.events import testing
from crowdraise.events.models import OutboxEvent
from crowdraise.jobs import services
from crowdraise.jobs.models import Job
from crowdraise.jobs.tasks import run_job, sweep_stuck

pytestmark = pytest.mark.django_db


def make(kind: str, owner: User, **params: Any) -> Job:
    with mock.patch.object(services, "_schedule"):
        return jobs.start(kind, owner=owner, target=("startup", "abc"), params=params)


def run(job: Job) -> Job:
    run_job.apply(args=(str(job.pk),))
    job.refresh_from_db()
    return job


def client_for(user: User | None) -> APIClient:
    client = APIClient()
    if user:
        client.force_authenticate(user)
    return client


def test_plat_f08_t01_happy_path(owner: User) -> None:
    job = make("test.ok", owner, a=1)
    assert job.status == "queued" and job.target_type == "startup" and job.target_id == "abc"
    run(job)
    assert job.status == "succeeded" and job.progress_pct == 100
    assert job.result == {"echo": {"a": 1}} and job.error is None
    assert job.attempts == 1 and job.started_at and job.finished_at
    event = OutboxEvent.objects.get(type="job.succeeded")
    assert event.payload == {
        "job_id": str(job.pk),
        "kind": "test.ok",
        "owner_id": str(owner.pk),
        "target_type": "startup",
        "target_id": "abc",
    }


def test_plat_f08_t02_owner_polls(owner: User) -> None:
    job = run(make("test.ok", owner))
    body = client_for(owner).get(f"/api/v1/jobs/{job.pk}").json()
    assert set(body) == {
        "id", "kind", "status", "progress_pct", "result", "error", "target_type", "target_id",
        "created_at", "started_at", "finished_at",
    }  # fmt: skip
    assert body["status"] == "succeeded" and body["progress_pct"] == 100 and body["kind"] == "test.ok"


def test_plat_f08_t03_other_user_gets_404(owner: User, other: User) -> None:
    job = make("test.ok", owner)
    response = client_for(other).get(f"/api/v1/jobs/{job.pk}")
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
    missing = client_for(owner).get("/api/v1/jobs/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404 and missing.json() == response.json() | {"error": missing.json()["error"]}


def test_plat_f08_t04_anonymous_is_401(owner: User) -> None:
    job = make("test.ok", owner)
    response = client_for(None).get(f"/api/v1/jobs/{job.pk}")
    assert response.status_code == 401
    assert client_for(None).post(f"/api/v1/jobs/{job.pk}/retry").status_code == 401


def test_plat_f08_t05_domain_error(owner: User) -> None:
    job = run(make("test.domain_error", owner))
    assert job.status == "failed" and job.result is None
    assert job.error == {"code": "quota_exceeded", "message": "You are out of quota."}
    assert OutboxEvent.objects.filter(type="job.failed").count() == 1


def test_plat_f08_t06_crash_hides_internals(owner: User, json_logs: list[dict[str, Any]]) -> None:
    job = run(make("test.crash", owner))
    assert job.status == "failed"
    assert job.error == {"code": "internal_error", "message": "The job failed."}
    body = client_for(owner).get(f"/api/v1/jobs/{job.pk}").text
    assert "KeyError" not in body and "missing" not in body
    crashed = [r for r in json_logs if r.get("event") == "job.crashed"]
    assert crashed and crashed[0]["job_id"] == str(job.pk)
    assert "KeyError" in str(crashed[0].get("exception", ""))


def test_plat_f08_t07_retryable_then_ok(owner: User) -> None:
    job = run(make("test.retryable", owner, fail_times=2))
    assert job.status == "succeeded" and job.attempts == 3
    assert job.result == {"calls": 3}


def test_plat_f08_t07b_retryable_exhausted(owner: User) -> None:
    job = run(make("test.retryable", owner, fail_times=99))
    assert job.status == "failed" and job.attempts == 3
    assert job.error == {"code": "internal_error", "message": "The job failed."}


def test_plat_f08_t08_retry_endpoint(owner: User) -> None:
    job = run(make("test.domain_error", owner))
    with mock.patch.object(services, "_schedule") as schedule:
        response = client_for(owner).post(f"/api/v1/jobs/{job.pk}/retry")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "queued" and body["error"] is None and body["progress_pct"] == 0
    schedule.assert_called_once_with(str(job.pk))
    job.refresh_from_db()
    assert job.params == {} and job.status == "queued"


def test_plat_f08_t09_retry_not_failed_is_409(owner: User) -> None:
    for job in (make("test.ok", owner), run(make("test.ok", owner))):  # queued, succeeded
        response = client_for(owner).post(f"/api/v1/jobs/{job.pk}/retry")
        assert response.status_code == 409 and response.json()["error"]["code"] == "job_not_retryable"


def test_plat_f08_t10_retry_by_other_user_is_404(owner: User, other: User) -> None:
    job = run(make("test.domain_error", owner))
    assert client_for(other).post(f"/api/v1/jobs/{job.pk}/retry").status_code == 404
    job.refresh_from_db()
    assert job.status == "failed"


def test_plat_f08_t11_progress_is_monotonic_and_clamped(owner: User) -> None:
    job = make("test.ok", owner)
    seen: list[int] = []
    with mock.patch.object(services, "on_progress", side_effect=lambda j: seen.append(j.progress_pct)):
        run(job)  # reports 40, 40, 20 then finishes: only the first 40 is a change
        assert seen == [40]
        other = make("test.ok", owner)
        jobs.progress(other, -5)  # clamped to 0: not an increase
        jobs.progress(other, 500)  # clamped to 100
        jobs.progress(other, 60)  # lower: ignored
    assert seen == [40, 100]
    assert Job.objects.get(pk=other.pk).progress_pct == 100


def test_plat_f08_t12_unknown_kind(owner: User) -> None:
    with pytest.raises(ValueError, match="unknown job kind"):
        jobs.start("no.such_kind", owner=owner)
    assert Job.objects.count() == 0


def test_plat_f08_t13_sweeper_fails_stuck_jobs(owner: User) -> None:
    stuck = make("test.ok", owner)
    fresh = make("test.ok", owner)
    now = timezone.now()
    Job.objects.filter(pk=stuck.pk).update(status="running", started_at=now - timedelta(minutes=16))
    Job.objects.filter(pk=fresh.pk).update(status="running", started_at=now - timedelta(minutes=1))
    assert sweep_stuck.apply().get() == 1
    stuck.refresh_from_db()
    fresh.refresh_from_db()
    assert stuck.status == "failed" and stuck.error == {"code": "job_timeout", "message": "The job took too long."}
    assert fresh.status == "running"
    assert OutboxEvent.objects.filter(type="job.failed").count() == 1


@pytest.mark.django_db(transaction=True)
def test_plat_f08_t14_rolled_back_start_leaves_nothing(owner: User) -> None:
    class Boom(Exception):
        pass

    with mock.patch.object(run_job, "delay") as delay, pytest.raises(Boom), transaction.atomic():
        jobs.start("test.ok", owner=owner)
        raise Boom
    assert Job.objects.count() == 0
    delay.assert_not_called()


@pytest.mark.django_db(transaction=True)
def test_plat_f08_start_schedules_after_commit(owner: User) -> None:
    with mock.patch.object(run_job, "delay") as delay:
        with transaction.atomic():
            job = jobs.start("test.ok", owner=owner)
            delay.assert_not_called()
        delay.assert_called_once_with(str(job.pk))


def test_plat_f08_t15_regression_duplicate_delivery_and_events(owner: User) -> None:
    job = run(make("test.ok", owner))
    run_job.apply(args=(str(job.pk),))  # broker redelivers: must not run twice
    job.refresh_from_db()
    assert job.attempts == 1 and OutboxEvent.objects.filter(type="job.succeeded").count() == 1
    seen: list[OutboxEvent] = []
    event_registry.subscribe("job.succeeded")(seen.append)
    assert testing.drain() >= 1 and [e.payload["job_id"] for e in seen] == [str(job.pk)]


def test_plat_f08_reader_hook(owner: User, other: User) -> None:
    from crowdraise.jobs import registry

    job = make("test.ok", owner)
    saved = list(registry._readers)
    try:
        jobs.register_reader(lambda user, j: user.pk == other.pk)
        assert client_for(other).get(f"/api/v1/jobs/{job.pk}").status_code == 200
        assert client_for(other).post(f"/api/v1/jobs/{job.pk}/retry").status_code == 404  # retry stays owner-only
    finally:
        registry._readers[:] = saved
