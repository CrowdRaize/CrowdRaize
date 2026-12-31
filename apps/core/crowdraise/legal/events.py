"""Event handlers of the legal module. They only queue work."""

from crowdraise import events
from crowdraise.events.models import OutboxEvent


@events.subscribe("contract.draft_ready")
def on_draft_ready(event: OutboxEvent) -> None:
    from crowdraise.legal import briefing

    briefing.start_for_both(event.payload["version_id"])
