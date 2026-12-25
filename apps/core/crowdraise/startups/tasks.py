from typing import Any

from celery import shared_task


@shared_task(name="startups.form_d_reminders", ignore_result=True)
def form_d_reminders() -> dict[str, Any]:
    """Daily 09:00 UTC (beat): Form D reminders on day 10 after the first sale and when overdue."""
    from crowdraise.startups import issuer

    return issuer.send_reminders()
