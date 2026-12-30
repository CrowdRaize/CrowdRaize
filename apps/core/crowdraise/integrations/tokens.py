"""Access-token freshness and auth-failure handling (DASH-F03 rule 9)."""

import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.audit import services as audit
from crowdraise.integrations import constants as c
from crowdraise.integrations.models import Integration
from crowdraise.integrations.providers import InvalidGrant, NotSupported
from crowdraise.notifications import notify
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = logging.getLogger(__name__)


class IntegrationAuthError(DomainError):
    def __init__(self, integration: Integration) -> None:
        super().__init__("integration_auth_failed", expired_text(integration.provider), 409, {})


def expired_text(provider: str) -> str:
    return f"Your {c.PROVIDER_NAMES[provider]} connection expired. Reconnect to keep syncing."


def mark_auth_failed(integration: Integration) -> None:
    """Move to `error`, tell the founder once a day and emit `integration.token_expired`."""
    with transaction.atomic():
        row = Integration.objects.select_for_update(no_key=True).get(pk=integration.pk)
        if row.status == c.ERROR:
            return
        row.status = c.ERROR
        row.last_error = expired_text(row.provider)
        row.save(update_fields=["status", "last_error", "updated_at"])
        audit.record(
            actor=None,
            action="integration.token_expired",
            target_type="integration",
            target_id=row.pk,
            data={"provider": row.provider, "startup_id": str(row.startup_id)},
        )
        notify(
            row.founder_id,
            "integration.token_expired",
            body=expired_text(row.provider),
            payload={"integration_id": str(row.pk), "startup_id": str(row.startup_id), "provider": row.provider},
            path=f"/startups/{row.startup_id}/integrations",
            dedupe_key=f"integration.token_expired:{row.pk}:{timezone.now().date()}",
        )
        events.emit(
            "integration.token_expired",
            {"integration_id": str(row.pk), "startup_id": str(row.startup_id), "provider": row.provider},
            dedupe_key=f"integration.token_expired:{row.pk}:{timezone.now().date()}",
        )
    integration.status, integration.last_error = row.status, row.last_error


def ensure_fresh(integration_id: UUID) -> str:
    """The decrypted access token, refreshed first when it expires within 60 s."""
    integration = Integration.objects.get(pk=integration_id)
    expires = integration.token_expires_at
    if expires is None or expires - timezone.now() > timedelta(seconds=c.REFRESH_MARGIN_SECONDS):
        return str(integration.enc_access_token)
    provider = providers.get(c.OAUTH_PROVIDER[integration.provider])
    with transaction.atomic():
        row = Integration.objects.select_for_update(no_key=True).get(pk=integration_id)
        expires = row.token_expires_at
        if expires is None or expires - timezone.now() > timedelta(seconds=c.REFRESH_MARGIN_SECONDS):
            return str(row.enc_access_token)
        try:
            tokens: Any = provider.refresh(refresh_token=row.enc_refresh_token)
        except (InvalidGrant, NotSupported):
            failed = True
        except (ProviderError, ProviderUnavailable):
            raise ProviderUnavailable(c.OAUTH_PROVIDER[row.provider]) from None
        else:
            failed = False
            row.enc_access_token = tokens.access_token
            if tokens.refresh_token:
                row.enc_refresh_token = tokens.refresh_token
            row.token_expires_at = timezone.now() + timedelta(seconds=tokens.expires_in) if tokens.expires_in else None
            row.save(update_fields=["enc_access_token", "enc_refresh_token", "token_expires_at", "updated_at"])
            return str(row.enc_access_token)
    if failed:
        mark_auth_failed(integration)
        raise IntegrationAuthError(integration)
    raise AssertionError("unreachable")
