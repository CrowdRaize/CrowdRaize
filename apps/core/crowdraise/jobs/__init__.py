"""Background jobs (PLAT-F08): one way to run slow work off the request and let the client poll it.

    @jobs.register("pitch.generate_artifacts")        # in <app>/jobs.py, discovered at startup
    def generate(job, *, startup_id): jobs.progress(job, 40); return {"count": 3}

    job = jobs.start("pitch.generate_artifacts", owner=user, target=("startup", startup.id), params={...})

Import-safe before the app registry is ready; model-touching code is imported lazily.
"""

from typing import TYPE_CHECKING, Any

from crowdraise.jobs.registry import Retryable, register, register_reader

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.jobs.models import Job

__all__ = ["Retryable", "progress", "register", "register_reader", "start"]


def start(
    kind: str, *, owner: "User", target: tuple[str, object] | None = None, params: dict[str, Any] | None = None
) -> "Job":
    from crowdraise.jobs import services

    return services.start(kind, owner=owner, target=target, params=params)


def progress(job: "Job", pct: int) -> None:
    from crowdraise.jobs import services

    services.progress(job, pct)
