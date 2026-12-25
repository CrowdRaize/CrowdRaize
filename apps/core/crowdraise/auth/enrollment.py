"""Authenticator-app enrolment and recovery codes for admins (AUTH-F11)."""

import uuid
from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.audit import services as audit
from crowdraise.auth import mfa
from crowdraise.auth.models import AdminProfile, RefreshToken
from crowdraise.platform.errors import DomainError


def already_enrolled() -> DomainError:
    return DomainError("mfa_already_enrolled", "An authenticator app is already set up for this account.", 409)


def not_started() -> DomainError:
    return DomainError("mfa_enroll_not_started", "Start setting up the authenticator app first.", 409)


def start(user: Any) -> dict[str, str]:
    """A new secret for an admin who has not confirmed one yet (replacing an unconfirmed secret)."""
    with transaction.atomic():
        profile = mfa.lock_profile(user.pk)
        if profile.totp_confirmed_at is not None:
            raise already_enrolled()
        secret = mfa.new_secret()
        profile.totp_secret = secret
        profile.last_totp_step = None
        profile.save(update_fields=["totp_secret", "last_totp_step", "updated_at"])
        audit.record(actor=user, action="admin.2fa_enrol_started", target_type="user", target_id=user.pk)
    return {"otpauth_uri": mfa.otpauth_uri(user.email, secret), "secret": secret}


def _attempt_confirm(user: Any, code: str, family_id: uuid.UUID) -> list[str] | DomainError:
    with transaction.atomic():
        profile = mfa.lock_profile(user.pk)
        now = timezone.now()
        lock = mfa.locked(profile, now)
        if lock is not None:
            return lock
        if profile.totp_confirmed_at is not None:
            return already_enrolled()
        if not profile.totp_secret:
            return not_started()
        if not mfa.check_totp(profile, code.strip(), now=now.timestamp()):
            return mfa.record_failure(profile, now, method="totp")
        codes = mfa.issue_recovery_codes(profile)
        mfa.reset_failures(profile)
        profile.totp_confirmed_at = now
        profile.save(
            update_fields=[
                "totp_confirmed_at", "recovery_codes", "last_totp_step",
                "failed_2fa_count", "last_failed_2fa_at", "locked_until", "updated_at",
            ]
        )  # fmt: skip
        RefreshToken.objects.filter(family_id=family_id).update(mfa=True, updated_at=now)  # both factors just proved
        audit.record(actor=user, action="admin.2fa_enrolled", target_type="user", target_id=user.pk)
        return codes


def confirm(user: Any, code: str, family_id: uuid.UUID) -> list[str]:
    """Check the first code, finish the enrolment, upgrade the current session. Returns the ten recovery codes."""
    outcome = _attempt_confirm(user, code, family_id)
    if isinstance(outcome, DomainError):
        raise outcome
    return outcome


def regenerate_recovery_codes(user: Any) -> list[str]:
    with transaction.atomic():
        profile: AdminProfile = mfa.lock_profile(user.pk)
        if profile.totp_confirmed_at is None:
            raise not_started()
        codes = mfa.issue_recovery_codes(profile)
        profile.save(update_fields=["recovery_codes", "updated_at"])
        audit.record(actor=user, action="admin.recovery_codes_regenerated", target_type="user", target_id=user.pk)
    return codes
