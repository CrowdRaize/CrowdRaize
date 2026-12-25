from celery import shared_task
from django.core.management import call_command


@shared_task(name="platform.purge_idempotency", ignore_result=True)
def purge_idempotency() -> None:
    """Daily 02:30 UTC (beat): delete expired idempotency records."""
    call_command("purge_idempotency")
