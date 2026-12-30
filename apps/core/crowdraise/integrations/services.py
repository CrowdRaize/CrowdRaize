"""Connect, list, select and disconnect (DASH-F03)."""

import logging
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.integrations import constants as c
from crowdraise.integrations import tokens
from crowdraise.integrations.models import Integration, OAuthState
from crowdraise.integrations.providers import InvalidGrant, code_challenge
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable
from crowdraise.startups import services as startup_services

logger = logging.getLogger(__name__)


def _provider(name: str) -> Any:
    return providers.get(c.OAUTH_PROVIDER[name])


def start_oauth(user: User, *, provider: str, startup_id: Any) -> str:
    startup = startup_services.get_owned(user, startup_id)
    existing = Integration.objects.filter(startup=startup, provider=provider).first()
    if existing is not None and existing.status == c.CONNECTED:
        raise DomainError("already_connected", f"{c.PROVIDER_NAMES[provider]} is already connected.", 409)
    with transaction.atomic():
        OAuthState.objects.filter(user=user, expires_at__lt=timezone.now()).delete()
        verifier = secrets.token_urlsafe(64)
        row = OAuthState.objects.create(
            user=user,
            startup=startup,
            provider=provider,
            state=secrets.token_urlsafe(32),
            code_verifier=verifier,
            expires_at=timezone.now() + timedelta(minutes=c.STATE_TTL_MINUTES),
        )
        audit.record(
            actor=user,
            action="integration.oauth_started",
            target_type="startup",
            target_id=startup.pk,
            data={"provider": provider, "startup_id": str(startup.pk)},
        )
    return str(
        _provider(provider).authorize_url(
            state=row.state, code_challenge=code_challenge(verifier), redirect_uri=settings.INTEGRATIONS_REDIRECT_URI
        )
    )


def _redirect(startup_id: Any, provider: str, status: str, reason: str | None = None) -> str:
    query = {"provider": provider, "status": status}
    if reason:
        query["reason"] = reason
    return f"{settings.FRONTEND_BASE_URL}/startups/{startup_id}/integrations/callback?{urlencode(query)}"


def handle_callback(*, code: str, state: str, error: str) -> str:
    """Finish a connect attempt. Always returns the URL to redirect the browser to."""
    invalid = f"{settings.FRONTEND_BASE_URL}/dashboard?integration_error=invalid_state"
    if not state:
        return invalid
    row = OAuthState.objects.select_related("user", "startup").filter(state=state).first()
    now = timezone.now()
    if row is None or row.consumed_at is not None or row.expires_at <= now:
        return invalid
    if OAuthState.objects.filter(pk=row.pk, consumed_at__isnull=True).update(consumed_at=now) != 1:
        return invalid
    provider, startup_id = row.provider, row.startup_id
    if error:
        return _redirect(
            startup_id, provider, "error", "access_denied" if error == "access_denied" else "provider_error"
        )
    user = row.user
    if user.status != UserStatus.ACTIVE or user.role != Role.FOUNDER or row.startup.owner_id != user.pk:
        return _redirect(startup_id, provider, "error", "not_allowed")
    try:
        result = _provider(provider).exchange_code(
            code=code, code_verifier=row.code_verifier, redirect_uri=settings.INTEGRATIONS_REDIRECT_URI
        )
    except ProviderUnavailable:
        return _redirect(startup_id, provider, "error", "provider_unavailable")
    except (ProviderError, KeyError, ValueError):
        return _redirect(startup_id, provider, "error", "exchange_failed")
    with transaction.atomic():
        integration = (
            Integration.objects.select_for_update(no_key=True).filter(startup=row.startup, provider=provider).first()
        )
        kept = integration.resources if integration and integration.account_ref == result.account_ref else []
        integration = integration or Integration(startup=row.startup, founder=user, provider=provider)
        integration.founder = user
        integration.enc_access_token = result.access_token
        integration.enc_refresh_token = result.refresh_token or ""
        integration.token_expires_at = now + timedelta(seconds=result.expires_in) if result.expires_in else None
        integration.scopes = list(result.scopes)
        integration.account_ref, integration.account_name = result.account_ref, result.account_name
        integration.resources = kept
        integration.status, integration.last_error, integration.consecutive_failures = c.CONNECTED, "", 0
        integration.save()
        audit.record(
            actor=user,
            action="integration.connected",
            target_type="integration",
            target_id=integration.pk,
            data={"provider": provider, "startup_id": str(startup_id)},
        )
        events.emit(
            "integration.connected",
            {"integration_id": str(integration.pk), "startup_id": str(startup_id), "provider": provider},
            dedupe_key=f"integration.connected:{integration.pk}:{now.isoformat()}",
        )
    return _redirect(startup_id, provider, "connected")


def for_owner(user: User, integration_id: Any) -> Integration:
    try:
        pk = UUID(str(integration_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    row = Integration.objects.select_related("startup").filter(pk=pk, startup__owner=user).first()
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    return row


def list_for_startup(user: User, startup_id: Any) -> list[Integration]:
    startup = startup_services.get_owned(user, startup_id)
    return list(Integration.objects.filter(startup=startup).order_by("provider"))


def _live_resources(integration: Integration) -> list[Any]:
    if integration.status != c.CONNECTED:
        raise DomainError("integration_not_connected", "This integration is not connected.", 409)
    name = c.PROVIDER_NAMES[integration.provider]
    unavailable = DomainError(
        "provider_unavailable", f"We couldn't load your resources from {name}. Try again.", 503, {}
    )
    try:
        token = tokens.ensure_fresh(integration.pk)
        return list(
            _provider(integration.provider).list_resources(access_token=token, account_ref=integration.account_ref)
        )
    except tokens.IntegrationAuthError:
        raise
    except InvalidGrant:
        tokens.mark_auth_failed(integration)
        raise tokens.IntegrationAuthError(integration) from None
    except (ProviderError, ProviderUnavailable):
        raise unavailable from None


def list_resources(user: User, integration_id: Any) -> list[dict[str, Any]]:
    integration = for_owner(user, integration_id)
    selected = {r["id"] for r in integration.resources}
    return [
        {"id": r.id, "name": r.name, "type": r.type, "selected": r.id in selected} for r in _live_resources(integration)
    ]


def set_resources(user: User, integration_id: Any, resource_ids: list[str]) -> Integration:
    integration = for_owner(user, integration_id)
    live = {r.id: r for r in _live_resources(integration)}
    unknown = [rid for rid in resource_ids if rid not in live]
    if unknown:
        raise DomainError(
            "validation_error",
            "Some resources are not available.",
            400,
            {"fields": {"resource_ids": [f"Unknown resource: {rid}" for rid in unknown]}},
        )
    with transaction.atomic():
        integration.resources = [{"id": r.id, "name": r.name, "type": r.type} for r in (live[i] for i in resource_ids)]
        integration.save(update_fields=["resources", "updated_at"])
        audit.record(
            actor=user,
            action="integration.resources_set",
            target_type="integration",
            target_id=integration.pk,
            data={"provider": integration.provider, "count": len(resource_ids)},
        )
        events.emit(
            "integration.resources_changed",
            {"integration_id": str(integration.pk)},
            dedupe_key=f"integration.resources_changed:{integration.pk}:{timezone.now().isoformat()}",
        )
    return integration


def disconnect(user: User, integration_id: Any) -> None:
    integration = for_owner(user, integration_id)
    if integration.status == c.REVOKED:
        return
    revoked = False
    try:
        revoked = bool(
            _provider(integration.provider).revoke(
                access_token=integration.enc_access_token, refresh_token=integration.enc_refresh_token
            )
        )
    except Exception:
        logger.warning("integrations.revoke_failed", extra={"integration_id": str(integration.pk)})
    with transaction.atomic():
        integration.enc_access_token = integration.enc_refresh_token = ""
        integration.token_expires_at = None
        integration.resources = []
        integration.status, integration.last_error = c.REVOKED, ""
        integration.save()
        audit.record(
            actor=user,
            action="integration.disconnected",
            target_type="integration",
            target_id=integration.pk,
            data={"provider": integration.provider, "revoked_at_provider": revoked},
        )
        events.emit(
            "integration.disconnected",
            {"integration_id": str(integration.pk), "startup_id": str(integration.startup_id)},
            dedupe_key=f"integration.disconnected:{integration.pk}:{timezone.now().isoformat()}",
        )


MANUAL_SYNC_SECONDS = 60


def request_sync(user: User, integration_id: Any) -> None:
    """On-demand sync: at most once a minute per integration (DASH-A12)."""
    from crowdraise.integrations.tasks import sync_one

    integration = for_owner(user, integration_id)
    if integration.status != c.CONNECTED:
        raise DomainError("integration_not_connected", "This integration is not connected.", 409)
    if not integration.resources:
        raise DomainError("no_resources_selected", "Choose what to sync first.", 409)
    if not cache.add(f"integ:manual:{integration.pk}", 1, MANUAL_SYNC_SECONDS):
        raise DomainError(
            "rate_limited", "You can sync once a minute. Try again shortly.", 429, {"retry_after": MANUAL_SYNC_SECONDS}
        )
    sync_one.delay(str(integration.pk), "manual")
