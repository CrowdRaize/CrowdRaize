"""Celery tasks of the marketplace app."""

from celery import shared_task


@shared_task(name="marketplace.expire_pending", ignore_result=True)
def expire_pending_task() -> int:
    """Daily (beat): unpaid checkouts older than a week (MKT-F04)."""
    from crowdraise.marketplace import buying

    return buying.expire_pending()
