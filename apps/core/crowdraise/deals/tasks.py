"""Celery tasks of the deals app."""

from celery import shared_task


@shared_task(name="deals.run_agent", ignore_result=True, time_limit=180)
def run_agent(run_id: str) -> None:
    from crowdraise.deals import agent

    agent.execute(run_id)


@shared_task(name="deals.auto_agent", ignore_result=True)
def auto_agent(deal_id: str, party: str, seq: int) -> None:
    """The automatic run after an opposing message, unless a newer message rescheduled it."""
    from crowdraise.deals.auto import run_auto

    run_auto(deal_id, party, seq)


EXTRACT_RETRY_SECONDS = (30, 120, 600)


@shared_task(name="deals.extract_terms", bind=True, ignore_result=True, max_retries=3, time_limit=120)
def extract_terms(self, deal_id: str) -> None:  # type: ignore[no-untyped-def]
    """The orchestrator's term extraction (NEGO-F09). A failed call retries after 30 s, 120 s and 600 s, then stops:
    the next human message triggers it again."""
    from crowdraise.deals import extract

    try:
        extract.execute(deal_id)
    except extract.ExtractFailed as exc:
        if self.request.retries >= len(EXTRACT_RETRY_SECONDS):
            return
        raise self.retry(countdown=EXTRACT_RETRY_SECONDS[self.request.retries], exc=exc) from None


@shared_task(name="deals.evaluate_deadlocks", ignore_result=True)
def evaluate_deadlocks(deal_id: str, term_keys: list[str]) -> None:
    from crowdraise.deals import deadlock

    deadlock.evaluate(deal_id, term_keys)


@shared_task(name="deals.scan_deadlocks", ignore_result=True)
def scan_deadlocks() -> int:
    """Beat (every 15 minutes): the time rule for deadlocks."""
    from crowdraise.deals import deadlock

    return deadlock.scan()


@shared_task(name="deals.review_llm", ignore_result=True, soft_time_limit=55, time_limit=60)
def review_llm(summary_id: str) -> None:
    """The advisory LLM pass of the final review (NEGO-F13)."""
    from crowdraise.deals import review

    review.run_llm(summary_id)
