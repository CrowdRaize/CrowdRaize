"""Second factor for admins (AUTH-F11): TOTP (RFC 6238), recovery codes, the sign-in challenge and the lock.

Nothing here logs or audits a secret, a code or a challenge token. Every function that changes a profile expects the
caller to hold a row lock on it (`lock_profile`), so two parallel requests cannot spend the same code twice.
"""

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import quote, urlencode

import pyotp
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache

from crowdraise import events
from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.auth.models import AdminProfile
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError

ISSUER = "CrowdRaise"
DIGITS = 6
PERIOD_S = 30
WINDOW_STEPS = 1  # a code from the previous or the next step is accepted too
SECRET_BYTES_AS_BASE32 = 32  # 32 base32 characters = 160 bits
RECOVERY_CODE_COUNT = 10
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
RECOVERY_WARN_AT = 2
CHALLENGE_TTL_S = 300
LOCK_THRESHOLD = 5
LOCK_MINUTES = 15
FAILURE_WINDOW_MINUTES = 15
CHALLENGE_KEY = "auth:mfa:"
PROFILE_STATE_FIELDS = (
    "failed_2fa_count",
    "last_failed_2fa_at",
    "locked_until",
    "last_totp_step",
    "recovery_codes",
)

INVALID_CODE_MESSAGE = "That code didn't work. Try again."
MFA_REQUIRED_MESSAGE = "Finish signing in with your authenticator app."
LOCKED_NOTICE = "An admin account was locked after 5 wrong authenticator codes. Check the audit log."


def invalid_code(attempts_left: int) -> DomainError:
    return DomainError("mfa_invalid_code", INVALID_CODE_MESSAGE, 400, {"attempts_left": attempts_left})


def token_invalid() -> DomainError:
    return DomainError("mfa_token_invalid", "Your sign-in timed out. Start again.", 401)


def mfa_required() -> DomainError:
    return DomainError("mfa_required", MFA_REQUIRED_MESSAGE, 403)


def web_only() -> DomainError:
    return DomainError("admin_web_only", "Admin accounts can only sign in on the web.", 403)


def locked(profile: AdminProfile, now: Any) -> DomainError | None:
    """`423 account_locked` while the second-factor lock is on, else None."""
    if profile.locked_until is None or profile.locked_until <= now:
        return None
    seconds = max(1, int((profile.locked_until - now).total_seconds()))
    minutes = max(1, -(-seconds // 60))
    unit = "minute" if minutes == 1 else "minutes"
    return DomainError(
        "account_locked", f"Too many attempts. Try again in {minutes} {unit}.", 423, {"retry_after_s": seconds}
    )


def lock_profile(user_id: Any) -> AdminProfile:
    """The admin's profile with a row lock (`select_for_update`); call inside a transaction."""
    return AdminProfile.objects.select_for_update(no_key=True).select_related("user").get(user_id=user_id)


# --- TOTP ------------------------------------------------------------------------------------------------------------


def new_secret() -> str:
    return str(pyotp.random_base32(length=SECRET_BYTES_AS_BASE32))


def otpauth_uri(email: str, secret: str) -> str:
    label = quote(f"{ISSUER}:{email}", safe="@:")
    query = urlencode({"secret": secret, "issuer": ISSUER, "digits": DIGITS, "period": PERIOD_S})
    return f"otpauth://totp/{label}?{query}"


def _current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // PERIOD_S)


def check_totp(profile: AdminProfile, code: str, *, now: float | None = None) -> bool:
    """True when `code` is valid for the profile's secret within ±1 step and its step was not used before. A valid
    code records its step on the profile (the caller saves it)."""
    secret = profile.totp_secret
    if not secret or len(code) != DIGITS or not code.isdigit():
        return False
    totp = pyotp.TOTP(secret, digits=DIGITS, interval=PERIOD_S)
    current = _current_step(now)
    last = profile.last_totp_step
    for step in range(current - WINDOW_STEPS, current + WINDOW_STEPS + 1):
        if hmac.compare_digest(totp.at(step * PERIOD_S), code):
            if last is not None and step <= last:
                return False  # this step (or a later one) was already used: a replay
            profile.last_totp_step = step
            return True
    return False


def current_code(secret: str, *, now: float | None = None) -> str:
    """The code for the current step (used by the shell and by tests)."""
    return str(pyotp.TOTP(secret, digits=DIGITS, interval=PERIOD_S).at(_current_step(now) * PERIOD_S))


# --- recovery codes --------------------------------------------------------------------------------------------------


def _new_recovery_code() -> str:
    raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def normalize_recovery_code(value: str) -> str | None:
    """`xxxx-xxxx` in lower case from any casing and with or without the hyphen; None when it cannot be one."""
    compact = value.strip().lower().replace("-", "")
    if len(compact) != 8 or any(char not in RECOVERY_ALPHABET for char in compact):
        return None
    return f"{compact[:4]}-{compact[4:]}"


def issue_recovery_codes(profile: AdminProfile) -> list[str]:
    """Replace every recovery code with new ones. Returns the plain codes, which are shown once and never stored."""
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    profile.recovery_codes = [make_password(code) for code in codes]
    return codes


def use_recovery_code(profile: AdminProfile, code: str) -> bool:
    """Spend a recovery code: True and removed from the list when it matches one."""
    normal = normalize_recovery_code(code)
    if normal is None:
        return False
    for index, hashed in enumerate(profile.recovery_codes):
        if check_password(normal, hashed):
            profile.recovery_codes = [*profile.recovery_codes[:index], *profile.recovery_codes[index + 1 :]]
            return True
    return False


# --- the sign-in challenge ----------------------------------------------------------------------


def _challenge_key(raw: str) -> str:
    return CHALLENGE_KEY + hashlib.sha256(raw.encode()).hexdigest()


def create_challenge(user: User) -> str:
    raw = secrets.token_urlsafe(32)
    cache.set(_challenge_key(raw), {"user_id": str(user.pk)}, CHALLENGE_TTL_S)
    return raw


def read_challenge(raw: str) -> str | None:
    """The user id the challenge belongs to, or None when it is unknown or expired. Does not consume it."""
    value = cache.get(_challenge_key(raw)) if raw else None
    return str(value["user_id"]) if isinstance(value, dict) and "user_id" in value else None


def consume_challenge(raw: str) -> bool:
    """Delete the challenge; True for the one caller that actually removed it."""
    return bool(cache.delete(_challenge_key(raw)))


# --- failures and the lock ----------------------------------------------------------------------


@dataclass(frozen=True)
class Attempt:
    ok: bool
    error: DomainError | None = None
    method: str = "totp"


def record_failure(profile: AdminProfile, now: Any, *, method: str) -> DomainError:
    """Count a wrong code (the count restarts after a quiet period), lock at the threshold and alert every Super
    Admin. Returns the error to answer with; the caller commits the profile and the audit entries."""
    window = timedelta(minutes=FAILURE_WINDOW_MINUTES)
    if profile.last_failed_2fa_at is None or now - profile.last_failed_2fa_at > window:
        profile.failed_2fa_count = 0
    profile.failed_2fa_count += 1
    profile.last_failed_2fa_at = now
    user = profile.user
    audit.record(
        actor=user,
        action="admin.2fa_failed",
        target_type="user",
        target_id=user.pk,
        data={"method": method, "failures": profile.failed_2fa_count},
    )
    if profile.failed_2fa_count < LOCK_THRESHOLD:
        profile.save(update_fields=["failed_2fa_count", "last_failed_2fa_at", "updated_at"])
        return invalid_code(LOCK_THRESHOLD - profile.failed_2fa_count)
    profile.locked_until = now + timedelta(minutes=LOCK_MINUTES)
    profile.save(update_fields=["failed_2fa_count", "last_failed_2fa_at", "locked_until", "updated_at"])
    audit.record(
        actor=user,
        action="admin.2fa_locked",
        target_type="user",
        target_id=user.pk,
        data={"failures": profile.failed_2fa_count, "lock_minutes": LOCK_MINUTES},
    )
    events.emit("admin.2fa_locked", {"user_id": str(user.pk)}, dedupe_key=f"2falock-event:{user.pk}:{now.isoformat()}")
    for super_admin_id in _active_super_admin_ids():
        notify(
            super_admin_id,
            "admin.2fa_locked",
            body=LOCKED_NOTICE,
            path="/admin/audit",
            dedupe_key=f"2falock:{user.pk}:{now.isoformat()}",
        )
    return locked(profile, now) or DomainError("account_locked", "Too many attempts. Try again later.", 423)


def _active_super_admin_ids() -> list[Any]:
    return list(
        AdminProfile.objects.filter(
            is_super_admin=True, deactivated_at__isnull=True, user__status=UserStatus.ACTIVE
        ).values_list("user_id", flat=True)
    )


def reset_failures(profile: AdminProfile) -> None:
    profile.failed_2fa_count = 0
    profile.last_failed_2fa_at = None
    profile.locked_until = None


def verify_code(profile: AdminProfile, code: str, now: Any) -> Attempt:
    """Check a TOTP code or a recovery code against the profile (which must be locked by the caller). Does not save."""
    cleaned = code.strip()
    if len(cleaned) == DIGITS and cleaned.isdigit():
        return Attempt(check_totp(profile, cleaned, now=now.timestamp()), method="totp")
    return Attempt(use_recovery_code(profile, cleaned), method="recovery")
