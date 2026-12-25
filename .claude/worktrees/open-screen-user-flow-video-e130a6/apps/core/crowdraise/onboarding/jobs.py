from typing import Any

from crowdraise import jobs
from crowdraise.jobs.models import Job


@jobs.register("onboarding.cv_extract")
def cv_extract(job: Job, **params: Any) -> dict[str, Any]:
    from crowdraise.onboarding import cv

    return cv.run_extraction(job, **params)
