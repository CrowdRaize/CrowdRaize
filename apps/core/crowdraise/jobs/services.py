"""Starting, running, retrying and sweeping jobs."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.jobs import registry
from crowdraise.jobs.models import Job
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

RETRY_DELAYS = (30, 120)  # seconds before retry 1 and 2 of a Retryable failure
GENERIC_ERROR = {"code": "internal_error", "message": "The job failed."}


class RetryScheduled(Exception):  # noqa: N818 - control flow for the Celery task, not an error
    """The job was put back in the queue after a Retryable failure; the task must ask Celery to retry."""

    def __init__(self, countdown: int) -> None:
        super().__init__(countdown)
        self.countdown = countdown


def on_progress(job: Job) -> None:
    """Push the new progress to the owner's real-time channel (best effort; the frontend refetches `GET /jobs/{id}`)."""
    rt.publish(
        f"user:{job.owner_id}",
        "job.progress",
        {"job_id": str(job.pk), "kind": job.kind, "status": job.status, "progress_pct": job.progress_pct},
    )


def _schedule(job_id: str) -> None:
    from crowdraise.jobs.tasks import run_job

    transaction.on_commit(lambda: run_job.delay(job_id))


def start(
    kind: str, *, owner: User, target: tuple[str, object] | None = None, params: dict[str, Any] | None = None
) -> Job:
    """Create a `queued` job and run it in a worker after the surrounding transaction commits.

    `target` is `(target_type, target_id)`, shown to the client so a page can find its job again.
    Raises `ValueError` for an unknown kind.
    """
    registry.get_function(kind)
    target_type, target_id = (target[0], str(target[1])) if target else ("", "")
    job = Job.objects.create(kind=kind, owner=owner, target_type=target_type, target_id=target_id, params=params or {})
    _schedule(str(job.pk))
    return job


def progress(job: Job, pct: int) -> None:
    """Record progress, clamped to 0-100. A lower value than the stored one is ignored."""
    pct = max(0, min(100, int(pct)))
    if Job.objects.filter(pk=job.pk, progress_pct__lt=pct).update(progress_pct=pct, updated_at=timezone.now()):
        job.progress_pct = pct
        on_progress(job)


def _finish(job_id: UUID | str, *, status: str, result: dict[str, Any] | None, error: dict[str, str] | None) -> Job:
    with transaction.atomic():
        job = Job.objects.select_for_update(no_key=True).get(pk=job_id)
        now = timezone.now()
        job.status = status
        job.result, job.error, job.finished_at = result, error, now
        if status == Job.Status.SUCCEEDED:
            job.progress_pct = 100
        job.save(update_fields=["status", "result", "error", "finished_at", "progress_pct", "updated_at"])
        events.emit(
            f"job.{status}",
            {
                "job_id": str(job.pk),
                "kind": job.kind,
                "owner_id": str(job.owner_id),
                "target_type": job.target_type,
                "target_id": job.target_id,
            },
            dedupe_key=f"job:{job.pk}:{job.attempts}:{status}",
        )
    return job


def run(job_id: str, retries_so_far: int, max_retries: int) -> Job | None:
    """Execute one attempt. Returns None if the job was not `queued` (duplicate delivery, already handled).

    Raises `RetryScheduled` when a `Retryable` failure has retries left.
    """
    claimed = Job.objects.filter(pk=job_id, status=Job.Status.QUEUED).update(
        status=Job.Status.RUNNING, started_at=timezone.now(), attempts=F("attempts") + 1, updated_at=timezone.now()
    )
    if not claimed:
        return None
    job = Job.objects.get(pk=job_id)
    structlog.contextvars.bind_contextvars(job_id=str(job.pk), job_kind=job.kind)
    try:
        result = registry.get_function(job.kind)(job, **job.params)
        return _finish(job.pk, status=Job.Status.SUCCEEDED, result=result, error=None)
    except registry.Retryable as exc:
        if retries_so_far < max_retries:
            Job.objects.filter(pk=job.pk).update(status=Job.Status.QUEUED, updated_at=timezone.now())
            logger.warning("job.retry_scheduled", error=str(exc), retries=retries_so_far + 1)
            raise RetryScheduled(RETRY_DELAYS[min(retries_so_far, len(RETRY_DELAYS) - 1)]) from exc
        logger.error("job.retries_exhausted", error=str(exc))
        return _finish(job.pk, status=Job.Status.FAILED, result=None, error=dict(GENERIC_ERROR))
    except DomainError as exc:
        return _finish(job.pk, status=Job.Status.FAILED, result=None, error={"code": exc.code, "message": exc.message})
    except Exception:
        logger.exception("job.crashed")
        return _finish(job.pk, status=Job.Status.FAILED, result=None, error=dict(GENERIC_ERROR))
    finally:
        structlog.contextvars.unbind_contextvars("job_id", "job_kind")


def retry(job: Job) -> Job:
    """Re-queue a failed job (owner only; the view checks). Raises `DomainError` 409 `job_not_retryable`."""
    with transaction.atomic():
        changed = Job.objects.filter(pk=job.pk, status=Job.Status.FAILED).update(
            status=Job.Status.QUEUED,
            error=None,
            result=None,
            progress_pct=0,
            started_at=None,
            finished_at=None,
            updated_at=timezone.now(),
        )
        if not changed:
            raise DomainError("job_not_retryable", "Only a failed job can be retried.", 409)
        _schedule(str(job.pk))
    job.refresh_from_db()
    return job


def sweep_stuck() -> int:
    """Fail `running` jobs older than `JOB_TIMEOUT_SECONDS`. Returns how many were failed."""
    cutoff = timezone.now() - timedelta(seconds=settings.JOB_TIMEOUT_SECONDS)
    ids = list(Job.objects.filter(status=Job.Status.RUNNING, started_at__lt=cutoff).values_list("pk", flat=True))
    swept = 0
    for job_id in ids:
        with transaction.atomic():
            still = Job.objects.select_for_update(no_key=True, skip_locked=True).filter(
                pk=job_id, status=Job.Status.RUNNING, started_at__lt=cutoff
            )
            if still.exists():
                _finish(
                    job_id,
                    status=Job.Status.FAILED,
                    result=None,
                    error={"code": "job_timeout", "message": "The job took too long."},
                )
                logger.error("job.timeout", job_id=str(job_id))
                swept += 1
    return swept
