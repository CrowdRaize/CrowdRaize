"""Handler used by the real-worker smoke test (PLAT-F07 T16); discovered like any app's events.py."""

from crowdraise import events
from crowdraise.events.models import OutboxEvent
from crowdraise.platform.tests.testapp.models import Note


@events.subscribe("smoke.happened")
def write_marker_note(event: OutboxEvent) -> None:
    Note.objects.create(text=event.payload["marker"])
