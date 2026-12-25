"""Pitch document kinds (PITCH-F04). F05-F07 register feasibility, deck, proposal and summary here."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.core.exceptions import ImproperlyConfigured

KIND_ORDER = ("feasibility", "deck", "proposal", "summary")
DEPENDENT_KINDS = ("deck", "proposal", "summary")


class ArtifactRenderError(Exception):
    """A document cannot be laid out (placeholder text, overflowing text). The artifact becomes `failed`."""

    def __init__(self, code: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.details = details or {}


@dataclass
class GenContext:
    """What a content function may use: the owner, the artifact row, the feasibility content for dependent kinds,
    and `ai` (labels of the last AI call, filled by `generate_slots`)."""

    user: Any
    artifact: Any
    feasibility: Any = None
    ai: dict[str, str] = field(default_factory=dict)
    feedback: dict[str, Any] | None = None


@dataclass(frozen=True)
class KindSpec:
    kind: str
    content_fn: Callable[[Any, GenContext], dict[str, Any]]
    render_fn: Callable[[dict[str, Any], Any, dict[str, Any]], bytes]
    format: str
    task: str
    prompt_id: str
    prompt_version: str
    schema_id: str


_kinds: dict[str, KindSpec] = {}


def register(
    kind: str,
    *,
    content_fn: Callable[[Any, GenContext], dict[str, Any]],
    render_fn: Callable[[dict[str, Any], Any, dict[str, Any]], bytes],
    format: str,  # noqa: A002
    task: str,
    prompt_id: str,
    prompt_version: str,
    schema_id: str,
) -> None:
    if kind in _kinds:
        raise ImproperlyConfigured(f"Document kind {kind!r} is already registered.")
    _kinds[kind] = KindSpec(kind, content_fn, render_fn, format, task, prompt_id, prompt_version, schema_id)


def get_spec(kind: str) -> KindSpec | None:
    return _kinds.get(kind)


def unregister(kind: str) -> None:
    _kinds.pop(kind, None)


def latest_ready(startup_id: Any, kind: str) -> Any:
    from crowdraise.startups.models import Artifact

    return Artifact.objects.filter(startup_id=startup_id, kind=kind, status="ready").order_by("-version").first()
