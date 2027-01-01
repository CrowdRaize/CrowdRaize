"""Devices and who gets a push (MOB-F01). Tokens are encrypted and never leave this module except to the provider."""

import hashlib
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, OuterRef, QuerySet
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.auth.models import RefreshToken
from crowdraise.mobile.models import Device

MAX_DEVICES = 10


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _live(user_id: UUID) -> QuerySet[Device]:
    """Devices whose sign-in still works. Every way to end a session (log out, log out everywhere, a new password, a
    suspension, a stolen token, expiry) ends its refresh tokens, so none of them has to know about devices."""
    session = RefreshToken.objects.filter(
        user_id=OuterRef("user_id"),
        family_id=OuterRef("session_id"),
        revoked_at=None,
        expires_at__gt=timezone.now(),
    )
    return Device.objects.filter(Exists(session), user_id=user_id, revoked_at=None).order_by("-last_seen", "-pk")


@transaction.atomic
def register(user: User, session_id: UUID, *, platform: str, token: str, app_version: str, locale: str = "") -> Device:
    """Save the phone. The same token again updates its row; another user's token moves to the caller (shared phone)."""
    User.objects.select_for_update().get(pk=user.pk)  # one registration at a time per user, for the limit below
    device, _ = Device.objects.update_or_create(
        token_hash=_hash(token),
        defaults={
            "user": user,
            "session_id": session_id,
            "platform": platform,
            "fcm_token": token,
            "app_version": app_version,
            "locale": locale,
            "last_seen": timezone.now(),
            "revoked_at": None,
        },
    )
    extra = list(_live(user.pk).values_list("pk", flat=True)[MAX_DEVICES:])
    if extra:
        _revoke(Device.objects.filter(pk__in=extra))
    return device


def remove(user: User, device_id: UUID) -> bool:
    """False when the device is not the user's. Removing it again is fine."""
    mine = Device.objects.filter(pk=device_id, user=user)
    _revoke(mine.filter(revoked_at=None))
    return mine.exists()


def _revoke(rows: QuerySet[Device]) -> None:
    now = timezone.now()
    rows.update(revoked_at=now, updated_at=now)


# --- For `notifications` ------------------------------------------------------------------------------------------


def push_tokens(user_id: UUID) -> list[str]:
    return [device.fcm_token for device in _live(user_id)[:MAX_DEVICES]]


def forget_tokens(tokens: list[str]) -> None:
    """The provider says these are dead (the app was removed)."""
    _revoke(Device.objects.filter(token_hash__in=[_hash(token) for token in tokens], revoked_at=None))
