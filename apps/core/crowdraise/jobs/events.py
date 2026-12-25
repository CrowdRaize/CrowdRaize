"""Tell the owner's browser that a job finished (PLAT-F15). The frontend then refetches `GET /jobs/{id}`."""

from crowdraise import events
from crowdraise.events.models import OutboxEvent
from crowdraise.platform import rt


def _push_final_status(event: OutboxEvent) -> None:
    payload = event.payload
    status = event.type.removeprefix("job.")
    rt.publish(
        f"user:{payload['owner_id']}",
        "job.updated",
        {"job_id": payload["job_id"], "kind": payload["kind"], "status": status},
    )


@events.subscribe("job.succeeded")
def on_job_succeeded(event: OutboxEvent) -> None:
    _push_final_status(event)


@events.subscribe("job.failed")
def on_job_failed(event: OutboxEvent) -> None:
    _push_final_status(event)
