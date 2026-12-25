from typing import Any

from celery import shared_task


@shared_task(name="contracts.fire_cooling_off_elapsed", ignore_result=True)
def fire_cooling_off_elapsed() -> dict[str, Any]:
    """Every 60 s (beat): move contracts whose cooling-off period has ended to ACTIVE."""
    from crowdraise.contracts import cooling_off

    return cooling_off.fire_elapsed()


@shared_task(name="contracts.expire_termination_requests", ignore_result=True)
def expire_termination_requests() -> int:
    from crowdraise.contracts.termination import expire

    return expire()
