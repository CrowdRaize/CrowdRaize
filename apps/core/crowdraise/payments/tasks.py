from celery import shared_task
from django.conf import settings


@shared_task(name="payments.deliver_fake_webhook", ignore_result=True, autoretry_for=(OSError,), max_retries=3)
def deliver_fake_webhook(body: str, headers: dict[str, str]) -> None:
    """Dev only: post a fake provider's signed webhook to this API, like the real provider would."""
    import httpx

    httpx.post(
        f"{settings.API_BASE_URL}/api/v1/webhooks/payments",
        content=body.encode(),
        headers={**headers, "Content-Type": "application/json"},
        timeout=10,
    )
