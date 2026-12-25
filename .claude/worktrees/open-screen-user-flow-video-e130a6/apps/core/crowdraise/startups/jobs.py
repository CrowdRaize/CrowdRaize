from typing import Any

from crowdraise import jobs
from crowdraise.jobs.models import Job


@jobs.register("pitch.artifact")
def pitch_artifact(job: Job, **params: Any) -> dict[str, Any]:
    from crowdraise.startups.artifacts import service

    return service.run_job(job, **params)
