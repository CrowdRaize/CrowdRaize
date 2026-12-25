from typing import Any

from celery import shared_task


@shared_task(name="integrations.sync_one", ignore_result=True)
def sync_one(integration_id: str, trigger: str) -> str:
    from crowdraise.integrations import sync

    return sync.run(integration_id, trigger).status


@shared_task(name="integrations.schedule_syncs", ignore_result=True)
def schedule_syncs() -> int:
    from crowdraise.integrations import sync

    return sync.schedule_all()


@shared_task(name="integrations.prune_snapshots", ignore_result=True)
def prune_snapshots() -> dict[str, Any]:
    from crowdraise.integrations import sync

    return sync.prune()


@shared_task(name="integrations.live_refresh_tick", ignore_result=True)
def live_refresh_tick() -> int:
    from crowdraise.integrations import progress

    return progress.live_tick()
