"""The one place that changes `User.status` (AUTH-F07). Every module imports `set_status` from here.

Hooks let other modules react inside the same transaction (holding contracts and payouts, anonymising their own data)
without AUTH knowing about them."""

from collections.abc import Callable
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

REASON_MAX = 1000
S = UserStatus
ALLOWED: dict[str, frozenset[str]] = {
    S.PENDING_EMAIL: frozenset({S.PENDING_ONBOARDING, S.DEACTIVATED}),
    S.PENDING_ONBOARDING: frozenset({S.PENDING_VERIFICATION, S.SUSPENDED, S.DEACTIVATED}),
    S.PENDING_VERIFICATION: frozenset({S.ACTIVE, S.REJECTED, S.PENDING_ONBOARDING, S.SUSPENDED, S.DEACTIVATED}),
    S.REJECTED: frozenset({S.PENDING_VERIFICATION, S.SUSPENDED, S.DEACTIVATED}),
    S.ACTIVE: frozenset({S.SUSPENDED, S.DEACTIVATED}),
    S.SUSPENDED: frozenset({S.DEACTIVATED}),  # plus the status before suspension, added per user
    S.DEACTIVATED: frozenset(),
}

StatusHook = Callable[[User, str, str, User | None], None]
DeactivationHook = Callable[[User], None]
DeactivationGuard = Callable[[User], str | None]

_status_hooks: list[StatusHook] = []
_deactivation_hooks: list[DeactivationHook] = []
_deactivation_guards: list[DeactivationGuard] = []


def register_status_hook(fn: StatusHook) -> None:
    """`fn(user, old, new, actor)` runs inside the transaction of every real status change, after the write."""
    if fn not in _status_hooks:
        _status_hooks.append(fn)


def register_deactivation_hook(fn: DeactivationHook) -> None:
    """`fn(user)` runs when an account is deactivated, so a module can anonymise its own data."""
    if fn not in _deactivation_hooks:
        _deactivation_hooks.append(fn)


def register_deactivation_guard(fn: DeactivationGuard) -> None:
    """`fn(user)` returns a reason code that blocks self-deactivation (for example an open held payment), or None."""
    if fn not in _deactivation_guards:
        _deactivation_guards.append(fn)


def deactivation_hooks() -> list[DeactivationHook]:
    return list(_deactivation_hooks)


def deactivation_blocker(user: User) -> str | None:
    for guard in _deactivation_guards:
        reason = guard(user)
        if reason is not None:
            return reason
    return None


def invalid_transition(old: str, new: str) -> DomainError:
    return DomainError(
        "invalid_status_transition", f"This account can't move from {old} to {new}.", 409, {"from": old, "to": new}
    )


def _reason_error(message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {"reason": [message]}})


def _allowed_from(user: User) -> frozenset[str]:
    allowed = ALLOWED[user.status]
    if user.status == UserStatus.SUSPENDED:
        return allowed | {user.status_before_suspension or UserStatus.ACTIVE}
    return allowed


def set_status(
    user: User, new_status: str, *, actor: User | None, reason: str | None = None, verification_review: bool = False
) -> User:
    """Move `user` to `new_status`. Locks the row, checks the transition table, audits, emits `user.status_changed`,
    ends the sessions on suspension or deactivation and runs the registered hooks. A change to the same status is a
    no-op. `reason` (at most 1,000 characters) is required when an admin makes the change."""
    new = str(new_status)
    if new not in UserStatus.values:
        raise ValueError(f"unknown status {new!r}")
    clean_reason = reason.strip() if reason else None
    if actor is not None and actor.role == Role.ADMIN and not clean_reason:
        raise _reason_error("A reason is required.")
    if clean_reason and len(clean_reason) > REASON_MAX:
        raise _reason_error(f"Use at most {REASON_MAX} characters.")
    with transaction.atomic():
        locked = User.objects.select_for_update(no_key=True).get(pk=user.pk)
        old = str(locked.status)
        if old == new:
            _copy_back(user, locked)
            return user
        return_to_verification = verification_review and old == S.ACTIVE and new in (S.PENDING_VERIFICATION, S.REJECTED)
        if new not in _allowed_from(locked) and not return_to_verification:
            raise invalid_transition(old, new)
        if new == UserStatus.SUSPENDED:
            locked.status_before_suspension = old
        elif old == UserStatus.SUSPENDED:
            locked.status_before_suspension = None
        locked.status = new
        locked.save(update_fields=["status", "status_before_suspension", "updated_at"])
        audit.record(
            actor=actor,
            action="user.status_changed",
            target_type="user",
            target_id=locked.pk,
            before={"status": old},
            after={"status": new},
            reason=clean_reason,
        )
        events.emit(
            "user.status_changed",
            {"user_id": str(locked.pk), "from": old, "to": new, "actor_id": str(actor.pk) if actor else None},
            dedupe_key=f"status:{locked.pk}:{new}:{timezone.now().isoformat()}",
        )
        if new in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
            from crowdraise.auth import sessions

            sessions.revoke_all(locked, "status_changed")
        _publish(locked, new)
        for hook in _status_hooks:
            hook(locked, old, new, actor)
    _copy_back(user, locked)
    return user


def _publish(user: User, new: str) -> None:
    from crowdraise.auth.next_step import resolve_next_step

    rt.publish(f"user:{user.pk}", "user.status_changed", {"status": new, "next_step": resolve_next_step(user)})


def _copy_back(user: User, locked: User) -> None:
    """Keep the caller's instance in step with the row that was changed."""
    fields: Any = ("status", "status_before_suspension", "token_version", "updated_at")
    for name in fields:
        setattr(user, name, getattr(locked, name))
