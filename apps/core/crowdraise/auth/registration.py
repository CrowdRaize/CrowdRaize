"""Registration, email verification and resend (AUTH-F01). Views call these; they hold the rules."""

import hashlib
from datetime import timedelta

import redis
import structlog
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus, normalize_email_address
from crowdraise.accounts.status import set_status
from crowdraise.audit import services as audit
from crowdraise.auth import mail, tokens
from crowdraise.auth.models import EmailToken
from crowdraise.auth.passwords import validate_password
from crowdraise.notifications import notify

logger = structlog.get_logger(__name__)

REGISTER_MESSAGE = "Check your email to finish creating your account."
RESEND_MESSAGE = "If an account needs verifying, we've sent a new link."
ALREADY_REGISTERED_BODY = (
    "Someone tried to create a CrowdRaise account with this email. If it was you, sign in or reset your password."
)


def verify_ttl() -> timedelta:
    return timedelta(hours=int(settings.AUTH_VERIFY_EMAIL_TTL_HOURS))


def resend_allowed(email: str) -> bool:
    return hourly_limit_allowed("auth:resend:", email, int(settings.AUTH_RESEND_PER_HOUR))


def hourly_limit_allowed(prefix: str, email: str, limit: int) -> bool:
    """Count one send attempt for `email`; True while it is within `limit` for the current hour.

    With the cache unreachable nothing is sent: a limiter that fails open would let anyone mail-bomb an address.
    """
    key = prefix + hashlib.sha256(email.encode()).hexdigest()
    try:
        cache.add(key, 0, timeout=3600)
        try:
            count = int(cache.incr(key))
        except ValueError:  # the window ended between add and incr
            cache.set(key, 1, timeout=3600)
            count = 1
    except (redis.RedisError, OSError):
        logger.warning("auth.limiter_unavailable", prefix=prefix)
        return False
    return count <= limit


def _send_verification(user: User) -> None:
    raw = tokens.issue_email_token(user, EmailToken.Purpose.VERIFY_EMAIL, verify_ttl())
    mail.send_token_email(user, EmailToken.Purpose.VERIFY_EMAIL, raw)


def _create(email: str, hashed_password: str, full_name: str, role: str) -> None:
    with transaction.atomic():
        user = User(email=email, full_name=full_name, role=role, status=UserStatus.PENDING_EMAIL)
        user.password = hashed_password
        user.save()
        _send_verification(user)
        events.emit(
            "user.registered",
            {"user_id": str(user.pk), "role": role, "method": "password"},
            dedupe_key=f"user.registered:{user.pk}",
        )
        audit.record(
            actor=user,
            action="auth.registered",
            target_type="user",
            target_id=user.pk,
            data={"role": role, "method": "password"},
        )


def _existing_account(user: User) -> None:
    """Same answer as a new registration; the owner hears about it by email instead."""
    with transaction.atomic():
        if user.status == UserStatus.PENDING_EMAIL:
            if resend_allowed(user.email):
                _send_verification(user)
            return
        notify(
            user.pk,
            "auth.already_registered",
            body=ALREADY_REGISTERED_BODY,
            path="/login",
            dedupe_key=f"already_registered:{user.pk}:{timezone.now().date().isoformat()}",
        )


def register(*, email: str, password: str, full_name: str, role: str = Role.UNASSIGNED) -> None:
    """Create an account, or quietly handle an existing one. The caller always answers 202 with `REGISTER_MESSAGE`."""
    email = normalize_email_address(email)
    validate_password(password, email=email)
    hashed = make_password(password)  # one Argon2 hash on every path, so timing does not reveal existing emails
    existing = User.objects.filter(email=email).first()
    if existing is None:
        try:
            _create(email, hashed, full_name.strip(), role)
            return
        except IntegrityError:  # a concurrent registration of the same email won the race
            existing = User.objects.filter(email=email).first()
            if existing is None:
                raise
    _existing_account(existing)


def verify_email(raw_token: str) -> User:
    """Confirm the address behind a verification link and move the user to `pending_onboarding`."""
    with transaction.atomic():
        user = tokens.consume_email_token(raw_token, EmailToken.Purpose.VERIFY_EMAIL)
        if user.status != UserStatus.PENDING_EMAIL:
            raise tokens.token_invalid(EmailToken.Purpose.VERIFY_EMAIL)  # rolls the "used" mark back; reveals nothing
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at", "updated_at"])
        set_status(user, UserStatus.PENDING_ONBOARDING, actor=user)
        events.emit("user.email_verified", {"user_id": str(user.pk)}, dedupe_key=f"user.email_verified:{user.pk}")
        audit.record(actor=user, action="auth.email_verified", target_type="user", target_id=user.pk)
    return user


def resend_verification(email: str) -> None:
    """Send a new link to a user who still needs to verify, at most `AUTH_RESEND_PER_HOUR` times an hour."""
    email = normalize_email_address(email)
    allowed = resend_allowed(email)
    user = User.objects.filter(email=email, status=UserStatus.PENDING_EMAIL).first()
    if user is not None and allowed:
        with transaction.atomic():
            _send_verification(user)
