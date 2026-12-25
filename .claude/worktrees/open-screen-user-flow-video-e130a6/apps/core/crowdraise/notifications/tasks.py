from typing import Any

from celery import Task, shared_task

from crowdraise.notifications import services


@shared_task(
    bind=True, name="notifications.send_delivery", ignore_result=True, max_retries=len(services.RETRY_COUNTDOWNS)
)
def send_delivery(self: Task[Any, Any], delivery_id: str) -> None:
    try:
        services.deliver(delivery_id, retries_so_far=self.request.retries)
    except services.DeliveryRetry as retry:
        cause = retry.__cause__ if isinstance(retry.__cause__, Exception) else None
        raise self.retry(exc=cause, countdown=retry.countdown) from None
