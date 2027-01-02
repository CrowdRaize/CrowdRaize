"""Celery tasks of the marketplace app."""

from celery import shared_task


@shared_task(name="marketplace.expire_pending", ignore_result=True)
def expire_pending_task() -> int:
    """Daily (beat): unpaid checkouts of agents (MKT-F04) and credits (MKT-F06) older than a week. Also
    picks up refunds whose worker died (MKT-F10)."""
    from crowdraise.marketplace import buying, credits, refunds

    refunds.sweep_pending()
    return buying.expire_pending() + credits.expire_pending()


@shared_task(name="marketplace.pay_sellers", ignore_result=True)
def pay_sellers_task() -> int:
    """Mondays at 07:00 UTC (beat): one payout per seller (MKT-F09)."""
    from crowdraise.marketplace import seller_payouts

    return seller_payouts.pay_sellers()


@shared_task(name="marketplace.seller_transfer", ignore_result=True)
def seller_transfer_task(payout_id: str) -> bool:
    from crowdraise.marketplace import seller_payouts

    return seller_payouts.send(payout_id)


@shared_task(name="marketplace.refund", ignore_result=True)
def refund_task(refund_id: str) -> bool:
    """The automatic retry of a refund (MKT-F10)."""
    from crowdraise.marketplace import refunds

    return refunds.execute(refund_id)
