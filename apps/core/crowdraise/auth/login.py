"""Password login with lockout (AUTH-F02). The view maps the result to the HTTP response and the refresh cookie."""

from dataclasses import dataclass, replace
from datetime import timedelta
from functools import lru_cache
from typing import Any

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus, normalize_email_address
from crowdraise.audit import services as audit
from crowdraise.auth import jwt, mfa
from crowdraise.auth.models import AdminProfile
from crowdraise.auth.permissions import admin_profile_of
from crowdraise.auth.sessions import start_session
from crowdraise.platform.errors import DomainError

CLIENTS = ("web", "mobile")
RESEND_URL = "/api/v1/auth/verify-email/resend"


@dataclass(frozen=True)
class LoginResult:
    user: User
    access_token: str
    expires_in: int
    refresh_token: str  # raw; the view puts it in a cookie (web) or the body (mobile)
    mfa: bool = False  # the new session passed the second factor
    recovery_codes_left: int | None = None  # set when a recovery code was just used and few are left


@dataclass(frozen=True)
class MfaChallenge:
    """Step 1 of an enrolled admin's sign-in: no tokens yet, only a short-lived token for step 2."""

    mfa_token: str
    expires_in: int = mfa.CHALLENGE_TTL_S


def invalid_credentials() -> DomainError:
    return DomainError("invalid_credentials", "Email or password is incorrect.", 401)


def account_locked(retry_after_s: int) -> DomainError:
    minutes = max(1, -(-retry_after_s // 60))
    unit = "minute" if minutes == 1 else "minutes"
    return DomainError(
        "account_locked", f"Too many attempts. Try again in {minutes} {unit}.", 423, {"retry_after_s": retry_after_s}
    )


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A hash with the current hasher's parameters, so an unknown email costs one verification like a known one."""
    return make_password("not-a-real-password")


def _burn_verification(password: str) -> None:
    check_password(password, _dummy_hash())


def _audit_failed(user: User | None, reason: str, **data: Any) -> None:
    audit.record(
        actor=None,
        action="auth.login_failed",
        target_type="user" if user else "auth",
        target_id=user.pk if user else "unknown",
        data={"reason": reason, **data},
    )


def record_failure(user: User, now: Any, reason: str) -> DomainError:
    """Count a failed attempt (the window restarts after a quiet period) and lock the account at the threshold."""
    window = timedelta(minutes=int(settings.AUTH_LOCKOUT_WINDOW_MINUTES))
    if user.last_failed_login_at is None or now - user.last_failed_login_at > window:
        user.failed_login_count = 0
    user.failed_login_count += 1
    user.last_failed_login_at = now
    locked = user.failed_login_count >= int(settings.AUTH_LOCKOUT_THRESHOLD)
    lock_for = timedelta(minutes=int(settings.AUTH_LOCKOUT_MINUTES))
    if locked:
        user.locked_until = now + lock_for
    user.save(update_fields=["failed_login_count", "last_failed_login_at", "locked_until", "updated_at"])
    _audit_failed(user, reason, count=user.failed_login_count)
    if not locked:
        return invalid_credentials()
    audit.record(
        actor=None,
        action="auth.locked",
        target_type="user",
        target_id=user.pk,
        data={"failures": user.failed_login_count, "lock_minutes": int(settings.AUTH_LOCKOUT_MINUTES)},
    )
    return account_locked(int(lock_for.total_seconds()))


def _attempt(email: str, password: str, *, client: str, request: Any) -> LoginResult | MfaChallenge | DomainError:
    """Run the checks in order inside one transaction and return the outcome instead of raising, so the counter, the
    lock and the audit entries are committed even when the answer is an error."""
    with transaction.atomic():
        # no_key: a plain FOR UPDATE blocks foreign-key checks on this user and deadlocks with the audit lock.
        user = User.objects.select_for_update(no_key=True).filter(email=normalize_email_address(email)).first()
        if user is None:
            _burn_verification(password)
            _audit_failed(None, "unknown_email")
            return invalid_credentials()
        now = timezone.now()
        if user.locked_until is not None and user.locked_until > now:
            return account_locked(max(1, int((user.locked_until - now).total_seconds())))
        if not user.has_usable_password():
            _burn_verification(password)  # a social-only account takes as long as any other
            return record_failure(user, now, "no_password")
        if not user.check_password(password):  # also re-hashes a password stored with older parameters
            return record_failure(user, now, "bad_password")
        if user.status == UserStatus.DEACTIVATED:
            return record_failure(user, now, "deactivated")
        profile = admin_profile_of(user)
        if user.role == Role.ADMIN and (profile is None or profile.deactivated_at is not None):
            return record_failure(user, now, "admin_deactivated")
        if user.status == UserStatus.PENDING_EMAIL:
            _audit_failed(user, "email_unverified")
            return DomainError(
                "email_unverified", "Verify your email address to sign in.", 403, {"resend_url": RESEND_URL}
            )
        if user.status == UserStatus.SUSPENDED:
            _audit_failed(user, "suspended")
            return DomainError("account_suspended", "This account is suspended. Contact support.", 403)
        user.failed_login_count = 0
        user.locked_until = None
        user.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
        if profile is not None:
            return _admin_first_step(user, profile, request, client=client, now=now)
        return finish_login(user, request, client=client, method="password")


def _admin_first_step(
    user: User, profile: Any, request: Any, *, client: str, now: Any
) -> LoginResult | MfaChallenge | DomainError:
    """An admin has passed the password: web only, not locked, then either the second-factor challenge (enrolled) or
    a restricted session for setting up the authenticator app (not enrolled)."""
    if client == "mobile":
        _audit_failed(user, "admin_web_only")
        return mfa.web_only()
    lock = mfa.locked(profile, now)
    if lock is not None:
        return lock
    if profile.totp_confirmed_at is not None:
        return MfaChallenge(mfa_token=mfa.create_challenge(user))
    return finish_login(user, request, client=client, method="password")


def finish_login(user: User, request: Any, *, client: str, method: str, mfa_passed: bool = False) -> LoginResult:
    """The success path shared by every way of signing in: start the session, mint the access token, audit it."""
    raw_refresh, row = start_session(user, request, mfa=mfa_passed)
    access, expires_in = jwt.mint_access(user, family_id=row.family_id)
    audit.record(
        actor=user,
        action="auth.login_succeeded",
        target_type="user",
        target_id=user.pk,
        data={"client": client, "method": method},
    )
    return LoginResult(user=user, access_token=access, expires_in=expires_in, refresh_token=raw_refresh, mfa=mfa_passed)


def login(email: str, password: str, *, client: str, request: Any) -> LoginResult | MfaChallenge:
    """Sign in with email and password. Raises `DomainError` (401, 403, 423) after the attempt is recorded. An
    enrolled admin gets an `MfaChallenge` instead of tokens."""
    outcome = _attempt(email, password, client=client, request=request)
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome


def _challenge_user(mfa_token: str) -> AdminProfile:
    user_id = mfa.read_challenge(mfa_token)
    profile = None
    if user_id is not None:
        profile = AdminProfile.objects.select_related("user").filter(user_id=user_id).first()
    if (
        profile is None
        or profile.deactivated_at is not None
        or profile.totp_confirmed_at is None
        or profile.user.status != UserStatus.ACTIVE
    ):
        raise mfa.token_invalid()
    return profile


def _attempt_second_step(mfa_token: str, code: str, request: Any) -> LoginResult | DomainError:
    """Step 2 inside one transaction; returns the outcome so a wrong code's counter and audit entries are committed."""
    profile = _challenge_user(mfa_token)
    with transaction.atomic():
        profile = mfa.lock_profile(profile.user_id)
        now = timezone.now()
        lock = mfa.locked(profile, now)
        if lock is not None:
            return lock  # the challenge is kept until it expires
        attempt = mfa.verify_code(profile, code, now)
        if not attempt.ok:
            return mfa.record_failure(profile, now, method=attempt.method)
        if not mfa.consume_challenge(mfa_token):
            return mfa.token_invalid()  # another request used this challenge first
        mfa.reset_failures(profile)
        left = len(profile.recovery_codes)
        profile.save(update_fields=[*mfa.PROFILE_STATE_FIELDS, "updated_at"])
        user = profile.user
        if attempt.method == "recovery":
            audit.record(
                actor=user,
                action="admin.recovery_code_used",
                target_type="user",
                target_id=user.pk,
                data={"codes_left": left},
            )
        result = finish_login(user, request, client="web", method="password+2fa", mfa_passed=True)
        if attempt.method == "recovery" and left <= mfa.RECOVERY_WARN_AT:
            return replace(result, recovery_codes_left=left)
        return result


def login_second_step(mfa_token: str, code: str, *, request: Any) -> LoginResult:
    """Finish an enrolled admin's sign-in with a TOTP or recovery code. Raises `DomainError` (400, 401, 423)."""
    outcome = _attempt_second_step(mfa_token, code, request)
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome
