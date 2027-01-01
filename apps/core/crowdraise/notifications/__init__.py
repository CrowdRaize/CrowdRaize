"""Notifications (PLAT-F16): `from crowdraise.notifications import notify`. Import-safe before apps are ready."""

from typing import Any
from uuid import UUID

__all__ = ["notify", "register_push_targets"]


def notify(
    user_id: UUID, event_type: str, *, body: str, payload: dict[str, Any] | None = None, path: str = "", dedupe_key: str
) -> None:
    """Tell a user about something (see `services.notify`). Must run inside a transaction."""
    from crowdraise.notifications import services

    services.notify(user_id, event_type, body=body, payload=payload, path=path, dedupe_key=dedupe_key)


def register_push_targets(fn: Any, *, on_unregistered: Any = None) -> None:
    from crowdraise.notifications import services

    services.register_push_targets(fn, on_unregistered=on_unregistered)
