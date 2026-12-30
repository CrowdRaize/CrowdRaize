"""Refresh-token sessions. A login starts a new family; AUTH-F03 rotates, revokes and lists them."""

import hashlib
import ipaddress
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.auth import jwt, mfa
from crowdraise.auth.models import RefreshToken
from crowdraise.notifications import notify
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.throttling import client_ip

USER_AGENT_MAX = 300


def hash_refresh_token(raw: str) -> str:
    """Hex SHA-256. 256 random bits need no salt, and a lookup by hash needs a fixed value."""
    return hashlib.sha256(raw.encode()).hexdigest()


def request_ip(request: Any) -> str | None:
    """The caller's address as `client_ip` finds it, or None when it is missing or not an IP address."""
    candidate = client_ip(request)
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def refresh_expiry(user: User, now: Any, family_started_at: Any) -> Any:
    """When a refresh token issued `now` expires: the refresh TTL, and for an admin never later than
    `AUTH_ADMIN_SESSION_HOURS` after the sign-in (AUTH-F11)."""
    expires = now + timedelta(days=int(settings.AUTH_REFRESH_TTL_DAYS))
    if user.role == Role.ADMIN:
        expires = min(expires, admin_session_end(family_started_at))
    return expires


def admin_session_end(family_started_at: Any) -> Any:
    return family_started_at + timedelta(hours=int(settings.AUTH_ADMIN_SESSION_HOURS))


def start_session(user: User, request: Any, *, mfa: bool = False) -> tuple[str, RefreshToken]:
    """Create the first refresh token of a new family. Returns `(raw_token, row)`; the raw token is shown once."""
    raw = secrets.token_urlsafe(32)
    now = timezone.now()
    row = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        jti=uuid.uuid4(),
        token_hash=hash_refresh_token(raw),
        user_agent=str(request.META.get("HTTP_USER_AGENT", ""))[:USER_AGENT_MAX],
        ip=request_ip(request),
        mfa=mfa,
        family_started_at=now,
        expires_at=refresh_expiry(user, now, now),
    )
    return raw, row


# --- AUTH-F03: rotation, reuse detection, revocation and the session list --------------------------------------------

REUSE_BODY = (
    "Someone used an old sign-in token for your CrowdRaise account, so we signed that device out. "
    "If this wasn't you, change your password."
)
REUSE_MESSAGE = "This session was signed out for your security. Sign in again."
INVALID_MESSAGE = "Your session is no longer valid. Sign in again."
SESSION_LIST_LIMIT = 50


def invalid_refresh_token() -> DomainError:
    return DomainError("invalid_refresh_token", INVALID_MESSAGE, 401)


def refresh_reuse_detected() -> DomainError:
    return DomainError("refresh_reuse_detected", REUSE_MESSAGE, 401)


@dataclass(frozen=True)
class RotateResult:
    user: User
    access_token: str
    expires_in: int
    refresh_token: str  # raw; the view puts it in a cookie (web) or the body (mobile)
    mfa: bool = False  # the session passed the second factor (admins only)


def family_has_mfa(family_id: uuid.UUID) -> bool:
    """Whether the session's newest refresh row is live and was started through the second factor."""
    row = RefreshToken.objects.filter(family_id=family_id).order_by("-created_at").values("mfa", "revoked_at").first()
    return row is not None and bool(row["mfa"]) and row["revoked_at"] is None  # the newest row is the live one


def _revoke_rows(rows: QuerySet[RefreshToken], reason: str, now: Any) -> int:
    return rows.filter(revoked_at__isnull=True).update(revoked_at=now, revoked_reason=reason, updated_at=now)


def revoke_family(family_id: uuid.UUID, reason: str) -> int:
    """Revoke every live token of one session. Returns how many rows changed."""
    return _revoke_rows(RefreshToken.objects.filter(family_id=family_id), reason, timezone.now())


def revoke_other_families(user: User, keep_family: uuid.UUID, reason: str) -> int:
    """Revoke every live token of the user except those of `keep_family` (the caller's own session)."""
    return _revoke_rows(RefreshToken.objects.filter(user=user).exclude(family_id=keep_family), reason, timezone.now())


def revoke_all(user: User, reason: str) -> None:
    """Sign the user out everywhere: older access tokens fail on `tv`, every live refresh token is revoked."""
    now = timezone.now()
    with transaction.atomic():
        locked = User.objects.select_for_update(no_key=True).get(pk=user.pk)
        locked.token_version += 1
        locked.save(update_fields=["token_version", "updated_at"])
        count = _revoke_rows(RefreshToken.objects.filter(user=locked), reason, now)
        audit.record(
            actor=locked,
            action="auth.logout_all",
            target_type="user",
            target_id=locked.pk,
            data={"reason": reason, "revoked_count": count},
        )
        rt.publish(f"user:{locked.pk}", "session.revoked", {"reason": reason})
    user.token_version = locked.token_version


def _handle_reuse(row: RefreshToken, now: Any) -> None:
    revoked = _revoke_rows(
        RefreshToken.objects.filter(family_id=row.family_id), RefreshToken.RevokedReason.REUSE_DETECTED, now
    )
    payload = {"user_id": str(row.user_id), "family_id": str(row.family_id)}
    events.emit("auth.refresh_reuse_detected", payload, dedupe_key=f"reuse:{row.family_id}")
    audit.record(
        actor=None,
        action="auth.refresh_reuse_detected",
        target_type="user",
        target_id=row.user_id,
        data={"family_id": str(row.family_id), "revoked_count": revoked},
    )
    notify(
        row.user_id,
        "security.refresh_reuse",
        body=REUSE_BODY,
        payload={"family_id": str(row.family_id)},
        path="/settings/security",
        dedupe_key=f"reuse:{row.family_id}",
    )


def _attempt_rotate(raw: str, request: Any, client: str) -> RotateResult | DomainError:
    """Decide inside one transaction and return the outcome, so the revocations of the failure branches are committed
    although the answer is an error."""
    now = timezone.now()
    with transaction.atomic():
        row = (
            RefreshToken.objects.select_for_update(no_key=True, of=("self",))
            .select_related("user")
            .filter(token_hash=hash_refresh_token(raw))
            .first()
        )
        if row is None or row.expires_at <= now:
            return invalid_refresh_token()
        if row.revoked_at is not None:
            if row.revoked_reason != RefreshToken.RevokedReason.ROTATED:
                return invalid_refresh_token()  # signed out on purpose: not a theft signal
            _handle_reuse(row, now)
            return refresh_reuse_detected()
        user = row.user
        if user.status in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
            _revoke_rows(
                RefreshToken.objects.filter(family_id=row.family_id), RefreshToken.RevokedReason.STATUS_CHANGED, now
            )
            return invalid_refresh_token()
        if user.role == Role.ADMIN:
            if client == "mobile":
                return mfa.web_only()
            if admin_session_end(row.family_started_at) <= now:
                return invalid_refresh_token()  # the 12-hour admin session is over, whatever the row's own expiry says
        new_raw = secrets.token_urlsafe(32)
        successor = RefreshToken.objects.create(
            user=user,
            family_id=row.family_id,
            jti=uuid.uuid4(),
            token_hash=hash_refresh_token(new_raw),
            user_agent=str(request.META.get("HTTP_USER_AGENT", ""))[:USER_AGENT_MAX],
            ip=request_ip(request),
            mfa=row.mfa,
            family_started_at=row.family_started_at,
            expires_at=refresh_expiry(user, now, row.family_started_at),
            last_used_at=now,
        )
        row.revoked_at = now
        row.revoked_reason = RefreshToken.RevokedReason.ROTATED
        row.replaced_by = successor
        row.last_used_at = now
        row.save(update_fields=["revoked_at", "revoked_reason", "replaced_by", "last_used_at", "updated_at"])
        access, expires_in = jwt.mint_access(user, family_id=row.family_id)
        return RotateResult(
            user=user, access_token=access, expires_in=expires_in, refresh_token=new_raw, mfa=successor.mfa
        )


def rotate(raw: str, request: Any, client: str = "web") -> RotateResult:
    """Exchange a refresh token for a new access token and a new refresh token of the same family.

    Raises `DomainError` 401 `invalid_refresh_token` or `refresh_reuse_detected` after the outcome is committed.
    """
    outcome = _attempt_rotate(raw, request, client)
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome


def logout(raw: str) -> None:
    """End the session of the presented token. An unknown or already-ended token is not an error."""
    with transaction.atomic():
        row = RefreshToken.objects.filter(token_hash=hash_refresh_token(raw)).first()
        if row is None:
            return
        count = revoke_family(row.family_id, RefreshToken.RevokedReason.LOGOUT)
        if count:
            audit.record(
                actor=row.user,
                action="auth.logout",
                target_type="user",
                target_id=row.user_id,
                data={"family_id": str(row.family_id)},
            )


def list_sessions(user: User) -> list[dict[str, Any]]:
    """One entry per live session (family), newest first, at most 50. Live = the family's latest token is unrevoked."""
    now = timezone.now()
    rows = RefreshToken.objects.filter(user=user, revoked_at__isnull=True, expires_at__gt=now).order_by(
        "-family_started_at"
    )[:SESSION_LIST_LIMIT]
    return [
        {
            "id": row.family_id,
            "user_agent": row.user_agent,
            "ip": row.ip,
            "created_at": row.family_started_at,
            "last_used_at": row.last_used_at,
            "mfa": row.mfa,
        }
        for row in rows
    ]


def revoke_session(user: User, family_id: uuid.UUID) -> None:
    """Sign out one of the user's own sessions. Another user's or an unknown family is `404 not_found`."""
    with transaction.atomic():
        live = RefreshToken.objects.filter(user=user, family_id=family_id)
        if not live.exists():
            raise DomainError("not_found", "Session not found.", 404)
        count = revoke_family(family_id, RefreshToken.RevokedReason.SESSION_REVOKED)
        if count:
            audit.record(
                actor=user,
                action="auth.session_revoked",
                target_type="user",
                target_id=user.pk,
                data={"family_id": str(family_id)},
            )
        rt.publish(f"user:{user.pk}", "session.revoked", {"reason": "session_revoked", "family_id": str(family_id)})
