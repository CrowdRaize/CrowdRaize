"""MATCH-F02 Celery tasks."""

from typing import Literal

from celery import shared_task
from django.db import OperationalError

from . import services


@shared_task(
    name="matching.recompute_investor",
    ignore_result=True,
    acks_late=True,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def recompute_investor(investor_id: str) -> int:
    return services.recompute_for_investor(investor_id)


@shared_task(
    name="matching.recompute_startup",
    ignore_result=True,
    acks_late=True,
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    max_retries=3,
)
def recompute_startup(startup_id: str, reason: Literal["published", "edited"]) -> int:
    return services.recompute_for_startup(startup_id, reason=reason)


@shared_task(name="matching.reconcile_scores", ignore_result=True, acks_late=True)
def reconcile_scores() -> dict[str, int]:
    return services.reconcile_scores()
