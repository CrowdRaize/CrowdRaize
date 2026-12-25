"""Single-use email tokens (verify email, reset password, admin invitation). Only SHA-256 hashes are stored."""

import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.auth.models import EmailToken
from crowdraise.platform.errors import DomainError

RESEND_URLS: dict[str, str] = {
    EmailToken.Purpose.VERIFY_EMAIL: "/api/v1/auth/verify-email/resend",
    EmailToken.Purpose.RESET_PASSWORD: "/api/v1/auth/password/reset",
}


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def token_invalid(purpose: str) -> DomainError:
    details = {"resend_url": RESEND_URLS[purpose]} if purpose in RESEND_URLS else {}
    return DomainError("token_invalid", "This link is invalid or has expired.", 400, details)


def issue_email_token(user: User, purpose: str, ttl: timedelta) -> str:
    """A new raw token for `user`. Every earlier unused token of the same purpose stops working."""
    now = timezone.now()
    raw = secrets.token_urlsafe(32)
    with transaction.atomic():
        EmailToken.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(used_at=now, updated_at=now)
        EmailToken.objects.create(user=user, purpose=purpose, token_hash=hash_token(raw), expires_at=now + ttl)
    return raw


def consume_email_token(raw: str, purpose: str) -> User:
    """Mark the token used and return its user, or raise `token_invalid` (missing, wrong purpose, used, expired).

    Call inside the transaction of whatever the token authorises: the row stays locked until it ends, and a failure
    after this call rolls the "used" mark back.
    """
    with transaction.atomic():
        token = (
            EmailToken.objects.select_for_update(of=("self",))
            .select_related("user")
            .filter(token_hash=hash_token(raw), purpose=purpose)
            .first()
        )
        now = timezone.now()
        if token is None or token.used_at is not None or token.expires_at <= now:
            raise token_invalid(purpose)
        token.used_at = now
        token.save(update_fields=["used_at", "updated_at"])
        return token.user
