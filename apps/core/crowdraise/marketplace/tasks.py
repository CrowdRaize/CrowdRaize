"""Celery tasks of the marketplace app."""

from celery import shared_task


@shared_task(name="marketplace.expire_pending", ignore_result=True)
def expire_pending_task() -> int:
    """Daily (beat): unpaid checkouts of agents (MKT-F04) and credits (MKT-F06) older than a week."""
    from crowdraise.marketplace import buying, credits

    return buying.expire_pending() + credits.expire_pending()
