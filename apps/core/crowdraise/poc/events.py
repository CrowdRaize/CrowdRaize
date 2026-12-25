"""Domain event handlers for crowdraise.poc (POC-F04+)."""

from __future__ import annotations

from crowdraise.events import registry
from crowdraise.events.models import OutboxEvent


@registry.subscribe("pitch.completed")
def on_pitch_completed(event: OutboxEvent) -> None:
    from crowdraise.poc import generation

    startup_id = event.payload.get("startup_id")
    if isinstance(startup_id, str) and startup_id:
        generation.start_initial_generation_on_pitch_completed(startup_id)
