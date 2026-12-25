"""Handler registry. Import-safe before the app registry is ready (no model imports at module level)."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from crowdraise.events.models import OutboxEvent

Handler = Callable[["OutboxEvent"], None]

# `<noun>.<past_verb>`; digits are allowed after the first dot because AUTH-F11 names an event `admin.2fa_locked`
EVENT_TYPE_PATTERN = re.compile(r"^[a-z_]+(\.[a-z0-9_]+)+$")
_handlers: dict[str, list[Handler]] = {}


def handler_path(handler: Handler) -> str:
    return f"{handler.__module__}.{handler.__qualname__}"


def subscribe(type: str) -> Callable[[Handler], Handler]:  # noqa: A002 - name fixed by the spec
    """Register `fn(event)` for an event type (`"*"` = every event). Handlers must be idempotent."""
    if type != "*" and not EVENT_TYPE_PATTERN.fullmatch(type):
        raise ValueError(f"invalid event type {type!r}; expected <noun>.<past_verb>")

    def decorator(handler: Handler) -> Handler:
        registered = _handlers.setdefault(type, [])
        if all(handler_path(h) != handler_path(handler) for h in registered):
            registered.append(handler)
        return handler

    return decorator


def handlers_for(event_type: str) -> list[Handler]:
    return [*_handlers.get(event_type, []), *_handlers.get("*", [])]
