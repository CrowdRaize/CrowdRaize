"""Provider hooks other modules register (pitch views, round details). Missing or failing provider -> None."""

import logging
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)
_providers: dict[str, Callable[..., Any]] = {}


def register_pitch_views_provider(fn: Callable[[Sequence[UUID], date], dict[UUID, dict[str, int]]]) -> None:
    _providers["pitch_views"] = fn


def register_round_provider(fn: Callable[[Sequence[UUID]], dict[UUID, dict[str, Any] | None]]) -> None:
    _providers["round"] = fn


def clear() -> None:
    _providers.clear()


def _call(name: str, *args: Any) -> Any:
    fn = _providers.get(name)
    if fn is None:
        return None
    try:
        return fn(*args)
    except Exception:
        logger.exception("dashboards.hook_failed", extra={"hook": name})
        return None


def pitch_views_for(startup_ids: Sequence[UUID], since: date) -> dict[UUID, dict[str, int]] | None:
    return _call("pitch_views", list(startup_ids), since)  # type: ignore[no-any-return]


def round_for(startup_ids: Sequence[UUID]) -> dict[UUID, dict[str, Any] | None] | None:
    return _call("round", list(startup_ids))  # type: ignore[no-any-return]


INDICATORS = ("on_track", "at_risk", "off_track", "unknown")


def register_indicator_provider(fn: Callable[[Sequence[UUID]], dict[UUID, str]]) -> None:
    _providers["indicator"] = fn


def indicator_for(startup_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Health indicator per startup; `unknown` when no provider, a failing provider or an invalid value."""
    raw = _call("indicator", list(startup_ids)) or {}
    return {sid: (str(raw[sid]) if raw.get(sid) in INDICATORS else "unknown") for sid in startup_ids}
