"""Domain events: transactional outbox plus Celery dispatch (PLAT-F07).

    with transaction.atomic():
        contract.save()
        events.emit("contract.state_changed", {"contract_id": str(contract.id)}, dedupe_key=...)

    @events.subscribe("contract.state_changed")
    def on_changed(event): ...   # in <app>/events.py, discovered at startup

This module must stay import-safe before Django's app registry is ready, so the model-touching code is imported
lazily inside `emit`.
"""

from typing import TYPE_CHECKING, Any

from crowdraise.events.registry import subscribe

if TYPE_CHECKING:
    from crowdraise.events.models import OutboxEvent

__all__ = ["emit", "subscribe"]


def emit(type: str, payload: dict[str, Any], dedupe_key: str | None = None) -> "OutboxEvent":  # noqa: A002
    from crowdraise.events import services

    return services.emit(type, payload, dedupe_key)
