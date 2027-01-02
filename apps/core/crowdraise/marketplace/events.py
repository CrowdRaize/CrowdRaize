"""Event handlers of the marketplace app."""

from crowdraise import events
from crowdraise.events.models import OutboxEvent


@events.subscribe("job.failed")
def on_job_failed(event: OutboxEvent) -> None:
    if event.payload.get("target_type") == "agent_run":
        from crowdraise.marketplace import runs

        runs.on_job_failed(event.payload["target_id"])
