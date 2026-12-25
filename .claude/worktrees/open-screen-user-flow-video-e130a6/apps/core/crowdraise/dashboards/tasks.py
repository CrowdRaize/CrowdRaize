from uuid import UUID

from celery import shared_task


@shared_task(name="dashboards.flush_invalidate", ignore_result=True)
def flush_invalidate(user_id: str) -> int:
    from crowdraise.dashboards import push

    return push.flush(UUID(user_id))
