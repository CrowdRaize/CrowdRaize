from typing import Any

from celery import Task, shared_task

from crowdraise.jobs import services

MAX_RETRIES = 2


@shared_task(bind=True, name="jobs.run_job", ignore_result=True, max_retries=MAX_RETRIES)
def run_job(self: Task[Any, Any], job_id: str) -> None:
    try:
        services.run(job_id, retries_so_far=self.request.retries, max_retries=MAX_RETRIES)
    except services.RetryScheduled as scheduled:
        raise self.retry(
            exc=scheduled.__cause__ if isinstance(scheduled.__cause__, Exception) else None,
            countdown=scheduled.countdown,
        ) from None


@shared_task(name="jobs.sweep_stuck", ignore_result=True)
def sweep_stuck() -> int:
    return services.sweep_stuck()
