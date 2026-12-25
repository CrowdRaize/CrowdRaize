from crowdraise import events
from crowdraise.events.models import OutboxEvent


@events.subscribe("integration.resources_changed")
def first_sync(event: OutboxEvent) -> None:
    from crowdraise.integrations.tasks import sync_one

    sync_one.delay(event.payload["integration_id"], "manual")


@events.subscribe("progress.updated")
def push_progress(event: OutboxEvent) -> None:
    from crowdraise.integrations.models import ProgressSnapshot
    from crowdraise.platform import rt

    payload = event.payload
    latest = (
        ProgressSnapshot.objects.filter(startup_id=payload["startup_id"], provider=payload["provider"])
        .order_by("-fetched_at")
        .first()
    )
    rt.publish(
        f"progress:{payload['startup_id']}",
        "progress.updated",
        {
            "startup_id": payload["startup_id"],
            "provider": payload["provider"],
            "fetched_at": latest.fetched_at.strftime("%Y-%m-%dT%H:%M:%SZ") if latest else None,
            "changed": payload["changed"],
        },
    )
