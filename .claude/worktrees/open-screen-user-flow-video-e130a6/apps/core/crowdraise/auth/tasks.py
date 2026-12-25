from typing import Any

import structlog
from celery import Task, shared_task

from crowdraise.auth import mail
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)


@shared_task(bind=True, name=mail.TASK_NAME, ignore_result=True, max_retries=len(mail.RETRY_COUNTDOWNS))
def send_token_email_task(self: Task[Any, Any], user_id: str, purpose: str, encrypted_token: str) -> None:
    try:
        mail.deliver_token_email(user_id, purpose, encrypted_token)
    except (ProviderError, ProviderUnavailable) as exc:
        if self.request.retries >= len(mail.RETRY_COUNTDOWNS):
            logger.error("auth.token_email_failed", user_id=user_id, purpose=purpose)
            return
        # argsrepr/kwargsrepr keep the encrypted token out of Celery's own logs on the retry message too
        retry: Any = self.retry
        raise retry(
            exc=exc,
            countdown=mail.RETRY_COUNTDOWNS[self.request.retries],
            argsrepr="[redacted]",
            kwargsrepr="[redacted]",
        ) from None


@shared_task(name="crowdauth.purge_refresh_tokens", ignore_result=True)
def purge_refresh_tokens() -> int:
    """Delete refresh tokens that expired or were revoked more than 30 days ago."""
    from datetime import timedelta

    from django.db.models import Q
    from django.utils import timezone

    from crowdraise.auth.models import RefreshToken

    cutoff = timezone.now() - timedelta(days=30)
    deleted, _ = RefreshToken.objects.filter(Q(expires_at__lt=cutoff) | Q(revoked_at__lt=cutoff)).delete()
    logger.info("auth.refresh_tokens_purged", deleted=deleted)
    return deleted
