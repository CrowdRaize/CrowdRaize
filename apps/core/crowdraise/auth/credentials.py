"""Password reset and change (AUTH-F05). Views call these; they hold the rules."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Any

import structlog
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User, UserStatus, normalize_email_address
from crowdraise.accounts.status import set_status
from crowdraise.audit import services as audit
from crowdraise.auth import jwt, login, mail, registration, sessions, tokens
from crowdraise.auth.models import EmailToken
from crowdraise.auth.passwords import validate_password
from crowdraise.notifications import notify
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

RESET_MESSAGE = "If an account exists for this email, we've sent a reset link."
RESET_DONE_MESSAGE = "Your password was changed. Sign in with your new password."
CHANGED_BODY = "Your CrowdRaise password was changed. If this wasn't you, reset it now and contact support."
CURRENT_WRONG = "Your current password is incorrect."
SAME_PASSWORD = "Choose a different password."  # noqa: S105 - a message, not a secret
NO_PASSWORD = "Use 'Forgot password' to set a password first."  # noqa: S105 - a message, not a secret
BLOCKED_STATUSES = (UserStatus.DEACTIVATED, UserStatus.SUSPENDED)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return make_password("not-a-real-password")


def _field_error(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _validate_new(password: str, email: str) -> None:
    """The policy check, with the error filed under `new_password` (the field the client sent)."""
    try:
        validate_password(password, email=email)
    except DomainError as exc:
        if exc.code != "weak_password":
            raise
        raise DomainError(
            exc.code, exc.message, exc.status, {"fields": {"new_password": exc.details["fields"]["password"]}}
        ) from None


def _notify_changed(user: User) -> None:
    notify(
        user.pk,
        "security.password_changed",
        body=CHANGED_BODY,
        path="/forgot-password",
        dedupe_key=f"pwchange:{user.pk}:{timezone.now().isoformat()}",
    )


def request_reset(email: str) -> None:
    """Send a reset link to an eligible account. The caller always answers 202 with `RESET_MESSAGE`."""
    email = normalize_email_address(email)
    make_password("not-a-real-password")  # one Argon2 hash on every path, so timing does not reveal the account
    allowed = registration.hourly_limit_allowed("auth:reset:", email, int(settings.AUTH_RESET_PER_HOUR))
    user = User.objects.filter(email=email).first()
    if user is None or user.status in BLOCKED_STATUSES or not allowed:
        return
    with transaction.atomic():
        raw = tokens.issue_email_token(
            user, EmailToken.Purpose.RESET_PASSWORD, timedelta(minutes=int(settings.AUTH_RESET_TTL_MINUTES))
        )
        mail.send_token_email(user, EmailToken.Purpose.RESET_PASSWORD, raw)
    logger.info("auth.password_reset_requested", user_id=str(user.pk))


def confirm_reset(raw_token: str, new_password: str) -> None:
    """Set a new password from a reset link. A weak password rolls back the "used" mark, so the link still works."""
    with transaction.atomic():
        user = tokens.consume_email_token(raw_token, EmailToken.Purpose.RESET_PASSWORD)
        if user.status in BLOCKED_STATUSES:
            raise tokens.token_invalid(EmailToken.Purpose.RESET_PASSWORD)
        _validate_new(new_password, user.email)
        now = timezone.now()
        user.set_password(new_password)
        user.failed_login_count = 0
        user.locked_until = None
        fields = ["password", "failed_login_count", "locked_until", "updated_at"]
        verified_now = user.status == UserStatus.PENDING_EMAIL
        if verified_now:
            user.email_verified_at = now  # the link proves the mailbox
            fields.append("email_verified_at")
        user.save(update_fields=fields)
        if verified_now:
            set_status(user, UserStatus.PENDING_ONBOARDING, actor=user)
            events.emit("user.email_verified", {"user_id": str(user.pk)}, dedupe_key=f"user.email_verified:{user.pk}")
        sessions.revoke_all(user, "password_changed")
        audit.record(actor=user, action="auth.password_reset", target_type="user", target_id=user.pk)
        _notify_changed(user)


@dataclass(frozen=True)
class ChangeResult:
    access_token: str
    expires_in: int


def _attempt_change(user_id: uuid.UUID, family_id: uuid.UUID, current: str, new: str) -> ChangeResult | DomainError:
    """Return the outcome instead of raising, so a wrong current password still commits the lockout counter."""
    with transaction.atomic():
        user = User.objects.select_for_update(no_key=True).get(pk=user_id)
        now = timezone.now()
        if user.locked_until is not None and user.locked_until > now:
            return login.account_locked(max(1, int((user.locked_until - now).total_seconds())))
        if not user.has_usable_password():
            return DomainError("no_password_set", NO_PASSWORD, 400)
        if not user.check_password(current):
            failure = login.record_failure(user, now, "bad_current_password")
            if failure.code == "account_locked":
                return failure
            return _field_error("current_password", CURRENT_WRONG)
        if user.check_password(new):
            return _field_error("new_password", SAME_PASSWORD)
        _validate_new(new, user.email)  # raises inside the block: nothing was changed yet
        user.set_password(new)
        user.token_version += 1
        user.failed_login_count = 0
        user.locked_until = None
        user.save(update_fields=["password", "token_version", "failed_login_count", "locked_until", "updated_at"])
        sessions.revoke_other_families(user, family_id, "password_changed")
        access, expires_in = jwt.mint_access(user, family_id=family_id)
        audit.record(actor=user, action="auth.password_changed", target_type="user", target_id=user.pk)
        _notify_changed(user)
        rt.publish(f"user:{user.pk}", "session.revoked", {"reason": "password_changed"})
        return ChangeResult(access_token=access, expires_in=expires_in)


def change_password(user: User, claims: Any, current: str, new: str) -> ChangeResult:
    """Change the signed-in user's password; every session except the caller's ends."""
    outcome = _attempt_change(user.pk, uuid.UUID(str(claims["fam"])), current, new)
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome
