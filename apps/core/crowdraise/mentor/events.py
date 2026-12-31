"""MENT event handlers. They only queue work."""

from django.db import transaction

from crowdraise.events import registry
from crowdraise.events.models import OutboxEvent


@registry.subscribe("mentor.answered")
def on_mentor_answered(event: OutboxEvent) -> None:
    from crowdraise.mentor.tasks import update_memory

    thread_id = event.payload["thread_id"]
    transaction.on_commit(lambda: update_memory.delay(thread_id))
