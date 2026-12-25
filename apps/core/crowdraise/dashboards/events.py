"""One idempotent subscriber per event in the section map; each only resolves people and queues a push."""

import logging
from collections.abc import Callable

from crowdraise import events
from crowdraise.dashboards import push, recipients
from crowdraise.dashboards.sections import EVENT_SECTIONS
from crowdraise.events.models import OutboxEvent

logger = logging.getLogger(__name__)


def _handler(event_type: str) -> Callable[[OutboxEvent], None]:
    def handle(event: OutboxEvent) -> None:
        try:
            users = recipients.users_for(event_type, event.payload)
            if users:
                push.invalidate(users, EVENT_SECTIONS[event_type])
        except Exception:
            logger.exception("dashboards.push_handler_failed", extra={"event_type": event_type})

    handle.__name__ = handle.__qualname__ = f"push_{event_type.replace('.', '_')}"
    return handle


for _event_type in EVENT_SECTIONS:
    events.subscribe(_event_type)(_handler(_event_type))
