"""Celery tasks of the milestones app."""

from celery import shared_task


@shared_task(name="milestones.escalate_reviews", ignore_result=True)
def escalate_reviews_task() -> int:
    """Every 15 minutes (beat): submitted milestones past their review window go to an Admin (MILE-F03)."""
    from crowdraise.milestones import services

    return services.escalate_due()


@shared_task(name="milestones.execute_release", ignore_result=True)
def execute_release_task(release_id: str) -> bool:
    """Provider steps of one posted release (MILE-F05); safe to rerun."""
    from uuid import UUID

    from crowdraise.milestones import releases

    return releases.execute(UUID(release_id))


@shared_task(name="milestones.send_payout", ignore_result=True)
def send_payout_task(payout_id: str) -> bool:
    """One automatic attempt to send a payout (MILE-F05); safe to rerun."""
    from uuid import UUID

    from crowdraise.milestones import payouts

    return payouts.send(UUID(payout_id))


@shared_task(name="milestones.process_pending_releases", ignore_result=True)
def process_pending_releases_task() -> dict[str, int]:
    """Every 15 minutes (beat): post waiting releases, run posted ones, send waiting payouts (MILE-F05)."""
    from crowdraise.milestones import releases

    return releases.process_pending()


@shared_task(name="milestones.process_reminders", ignore_result=True)
def process_reminders_task() -> dict[str, int]:
    """Hourly (beat): due reminders and overdue notices (MILE-F06)."""
    from crowdraise.milestones import reminders

    return reminders.process()


@shared_task(name="milestones.evaluate_completions", ignore_result=True)
def evaluate_completions_task() -> dict[str, int]:
    """Daily at 00:30 UTC (beat): complete contracts whose milestones are all done and whose term ended (MILE-F07)."""
    from crowdraise.milestones import completion

    return completion.evaluate_all()


@shared_task(name="milestones.apply_outcome", ignore_result=True)
def apply_outcome_task(dispute_id: str) -> bool:
    """The automatic retry of a dispute outcome whose money step failed (MILE-F10); finished steps are skipped."""
    from uuid import UUID

    from crowdraise.milestones import outcomes

    return outcomes.rerun(UUID(dispute_id), automatic=True)
