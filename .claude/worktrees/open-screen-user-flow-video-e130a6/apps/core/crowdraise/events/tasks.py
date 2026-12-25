from celery import shared_task

from crowdraise.events import services


@shared_task(name="events.dispatch_event", ignore_result=True)
def dispatch_event(event_id: str) -> None:
    services.dispatch(event_id)


@shared_task(name="events.dispatch_pending", ignore_result=True)
def dispatch_pending() -> int:
    return services.dispatch_pending()
