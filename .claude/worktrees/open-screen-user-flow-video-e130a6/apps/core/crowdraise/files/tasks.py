from typing import Any

from celery import Task, shared_task

from crowdraise.files import services


@shared_task(bind=True, name="files.scan_document", ignore_result=True, max_retries=len(services.RETRY_COUNTDOWNS))
def scan_document(self: Task[Any, Any], document_id: str) -> None:
    try:
        services.scan(document_id, retries_so_far=self.request.retries)
    except services.ScanRetryScheduled as scheduled:
        raise self.retry(
            exc=scheduled.__cause__ if isinstance(scheduled.__cause__, Exception) else None,
            countdown=scheduled.countdown,
        ) from None
