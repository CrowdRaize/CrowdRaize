"""Background jobs of the legal module (discovered at startup)."""

from typing import Any

from crowdraise import jobs
from crowdraise.jobs.models import Job


@jobs.register("legal.risk_analysis")
def risk_analysis(job: Job, **params: Any) -> dict[str, Any]:
    from crowdraise.legal import risk

    return risk.run_analysis(job, **params)


@jobs.register("legal.review_version")
def review_version(job: Job) -> dict[str, Any]:
    from crowdraise.legal import review

    return review.run(job)


@jobs.register("legal.generate_briefing")
def generate_briefing(job: Job, **params: Any) -> dict[str, Any]:
    from crowdraise.legal import briefing

    return briefing.run(job, **params)
