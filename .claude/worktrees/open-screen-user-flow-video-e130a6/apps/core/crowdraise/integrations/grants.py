"""Single-use MCP grants (DASH-F04 rule 2)."""

import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crowdraise.integrations import constants as c
from crowdraise.integrations import tokens
from crowdraise.integrations.models import Integration, McpGrant
from crowdraise.platform.errors import DomainError

GRANT_TTL_SECONDS = 60


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def issue(integration: Integration) -> str:
    raw = secrets.token_urlsafe(32)
    McpGrant.objects.create(
        integration=integration, token_hash=_hash(raw), expires_at=timezone.now() + timedelta(seconds=GRANT_TTL_SECONDS)
    )
    return raw


def redeem(raw: str) -> dict[str, object]:
    """Consume a grant atomically and return what the AI service needs. Every failure to find one is a plain 404."""
    now = timezone.now()
    with transaction.atomic():
        updated = McpGrant.objects.filter(token_hash=_hash(raw), consumed_at__isnull=True, expires_at__gt=now).update(
            consumed_at=now
        )
        if updated != 1:
            raise DomainError("not_found", "Not found.", 404)
        grant = McpGrant.objects.select_related("integration").get(token_hash=_hash(raw))
    integration = grant.integration
    if integration.status != c.CONNECTED:
        raise DomainError("integration_not_connected", "This integration is not connected.", 409)
    return {
        "provider": integration.provider,
        "access_token": tokens.ensure_fresh(integration.pk),
        "account_ref": integration.account_ref,
        "resources": integration.resources,
    }
