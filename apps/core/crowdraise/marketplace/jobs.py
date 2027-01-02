"""Background jobs of the marketplace app."""

from typing import Any

from crowdraise import jobs
from crowdraise.jobs.models import Job
from crowdraise.marketplace.constants import RUN_JOB


@jobs.register(RUN_JOB)
def run_agent(job: Job, *, run_id: str) -> dict[str, Any]:
    from crowdraise.marketplace import runs

    return runs.execute(job, run_id)
