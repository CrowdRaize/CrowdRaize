"""Self-service account deactivation and the admin suspend/reactivate service (AUTH-F07)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts import status as account_status
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.accounts.status import set_status
from crowdraise.audit import services as audit
from crowdraise.auth import login
from crowdraise.auth.models import EmailToken, SocialAccount
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError

DEACTIVATED_MESSAGE = "Your account has been deactivated."
CONFIRM_WORD = "DEACTIVATE"
FRESH_TOKEN_MINUTES = 10
SUSPENDED_BODY = "Your CrowdRaise account has been suspended. Reason: {reason}"
REINSTATED_BODY = "Your CrowdRaise account is active again. Note: {reason}"


def not_found() -> DomainError:
    return DomainError("not_found", "User not found.", 404)


def _admin_target_error() -> DomainError:
    return DomainError(
        "cannot_suspend_admin", "Admin accounts are managed by a Super Admin, not through this action.", 409
    )


def _target(user_id: uuid.UUID) -> User:
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        raise not_found()
    if user.role == Role.ADMIN:
        raise _admin_target_error()
    return user


def suspend(admin: User, user_id: uuid.UUID, reason: str) -> User:
    with transaction.atomic():
        user = _target(user_id)
        set_status(user, UserStatus.SUSPENDED, actor=admin, reason=reason)
        notify(
            user.pk,
            "account.suspended",
            body=SUSPENDED_BODY.format(reason=reason.strip()),
            path="/account-status",
            dedupe_key=f"suspend:{user.pk}:{timezone.now().isoformat()}",
        )
    return user


def reactivate(admin: User, user_id: uuid.UUID, reason: str) -> User:
    with transaction.atomic():
        user = _target(user_id)
        target_status = user.status_before_suspension or UserStatus.ACTIVE
        if user.status != UserStatus.SUSPENDED:
            raise account_status.invalid_transition(str(user.status), str(target_status))
        set_status(user, target_status, actor=admin, reason=reason)
        notify(
            user.pk,
            "account.reinstated",
            body=REINSTATED_BODY.format(reason=reason.strip()),
            path="/account-status",
            dedupe_key=f"reinstate:{user.pk}:{timezone.now().isoformat()}",
        )
    return user


def reauth_required() -> DomainError:
    return DomainError("reauth_required", "Sign in again, then deactivate.", 403)


def _field_error(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _fresh(claims: Any) -> bool:
    try:
        issued = datetime.fromtimestamp(int(claims["iat"]), tz=UTC)
    except (KeyError, TypeError, ValueError):
        return False
    return timezone.now() - issued <= timedelta(minutes=FRESH_TOKEN_MINUTES)


def _anonymise(user: User) -> None:
    user.email = f"deleted+{user.pk}@invalid"
    user.full_name = "Deleted user"
    user.set_unusable_password()
    user.deleted_at = timezone.now()
    user.save(update_fields=["email", "full_name", "password", "deleted_at", "updated_at"])
    SocialAccount.objects.filter(user=user).delete()
    EmailToken.objects.filter(user=user, used_at__isnull=True).delete()


def _attempt(user_id: uuid.UUID, claims: Any, password: str | None, confirm: str | None) -> DomainError | None:
    """Return the failure instead of raising, so a wrong password still commits the lockout counter."""
    with transaction.atomic():
        user = User.objects.select_for_update(no_key=True).get(pk=user_id)
        if user.role == Role.ADMIN:
            return DomainError("forbidden_role", "Your account type can't do this.", 403)
        now = timezone.now()
        if user.locked_until is not None and user.locked_until > now:
            return login.account_locked(max(1, int((user.locked_until - now).total_seconds())))
        if user.has_usable_password():
            if not password or not user.check_password(password):
                failure = login.record_failure(user, now, "bad_password_deactivate")
                return failure if failure.code == "account_locked" else _field_error("password", "Incorrect password.")
        else:
            if confirm != CONFIRM_WORD:
                return _field_error("confirm", f'Type "{CONFIRM_WORD}" to confirm.')
            if not _fresh(claims):
                return reauth_required()
        blocker = account_status.deactivation_blocker(user)
        if blocker is not None:
            return DomainError(
                "deactivation_blocked", "This account can't be deactivated yet.", 409, {"reason": blocker}
            )
        set_status(user, UserStatus.DEACTIVATED, actor=user)
        _anonymise(user)
        for hook in account_status.deactivation_hooks():
            hook(user)
        events.emit("user.deactivated", {"user_id": str(user.pk)}, dedupe_key=f"user.deactivated:{user.pk}")
        audit.record(actor=user, action="user.deactivated", target_type="user", target_id=user.pk)
        return None


def deactivate(user: User, claims: Any, *, password: str | None, confirm: str | None) -> None:
    """Deactivate the signed-in user's own account. Raises `DomainError` after the attempt is recorded."""
    failure = _attempt(user.pk, claims, password, confirm)
    if failure is not None:
        raise failure


__all__ = ["DEACTIVATED_MESSAGE", "deactivate", "reactivate", "suspend"]
