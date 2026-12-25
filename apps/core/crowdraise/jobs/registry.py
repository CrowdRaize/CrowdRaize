"""Job-kind and reader registries. Import-safe before the app registry is ready."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.jobs.models import Job

JobFunction = Callable[..., dict[str, Any]]
Reader = Callable[["User", "Job"], bool]

KIND_PATTERN = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_functions: dict[str, JobFunction] = {}
_readers: list[Reader] = []


class Retryable(Exception):
    """Raise from a job function for a transient failure: Celery retries after 30 s, then 120 s, then fails the job."""


def register(kind: str) -> Callable[[JobFunction], JobFunction]:
    """Register `fn(job, **params) -> dict` for a job kind such as `pitch.generate_artifacts`."""
    if not KIND_PATTERN.fullmatch(kind) or len(kind) > 64:
        raise ValueError(f"invalid job kind {kind!r}; expected dotted lower-case words, at most 64 characters")

    def decorator(fn: JobFunction) -> JobFunction:
        _functions[kind] = fn
        return fn

    return decorator


def get_function(kind: str) -> JobFunction:
    try:
        return _functions[kind]
    except KeyError:
        raise ValueError(f"unknown job kind {kind!r}") from None


def register_reader(reader: Reader) -> None:
    """Let another party read jobs (the admin area, later): `reader(user, job) -> bool`. None by default."""
    _readers.append(reader)


def can_read(user: "User", job: "Job") -> bool:
    return job.owner_id == user.pk or any(reader(user, job) for reader in _readers)
