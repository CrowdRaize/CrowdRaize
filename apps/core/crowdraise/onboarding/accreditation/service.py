"""Accreditation checks: start, result by webhook, validity and the permission helpers (ONBD-F13).

The only way a check becomes `verified` is `apply_webhook`. There is no admin or self-certification path."""

import uuid
from datetime import datetime, timedelta
from math import ceil
from typing import Any

import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.notifications import notify
from crowdraise.onboarding import eligibility
from crowdraise.onboarding.accreditation import WebhookEvent
from crowdraise.onboarding.models import AccreditationCheck, AccreditationWebhookEvent, InvestorProfile
from crowdraise.platform import providers
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

PROVIDER = "accreditation"
RENEWAL_WINDOW_DAYS = 14
Status = AccreditationCheck.Status


def _investor_only(user: User) -> None:
    if user.role != Role.INVESTOR:
        raise DomainError("forbidden_role", "Your account type can't do this.", 403)


def _latest(user: User) -> AccreditationCheck | None:
    return AccreditationCheck.objects.filter(investor=user).order_by("-created_at").first()


def current(user: User) -> AccreditationCheck | None:
    """The newest verified check that has not expired, else None."""
    return (
        AccreditationCheck.objects.filter(investor=user, status=Status.VERIFIED, expires_at__gt=timezone.now())
        .order_by("-expires_at")
        .first()
    )


def _derived_status(check: AccreditationCheck | None) -> str:
    if check is None:
        return "none"
    if check.status == Status.VERIFIED and (check.expires_at is None or check.expires_at <= timezone.now()):
        return "expired"
    return str(check.status)


def status_of(user: User) -> str:
    """`none | pending | verified | rejected | expired` (also shown in `/auth/me` for investors)."""
    if current(user) is not None:
        return "verified"
    latest = _latest(user)
    return "none" if latest is None else ("pending" if latest.status == Status.PENDING else _derived_status(latest))


def assert_current(user: User) -> AccreditationCheck:
    check = current(user)
    if check is not None:
        return check
    latest = _latest(user)
    expires = latest.expires_at.isoformat() if latest and latest.expires_at else None
    raise DomainError(
        "accreditation_required",
        "You need a current accredited-investor verification to sign or fund.",
        403,
        {"status": status_of(user), "expires_at": expires},
    )


def _days_left(check: AccreditationCheck | None) -> int | None:
    if check is None or check.status != Status.VERIFIED or check.expires_at is None:
        return None
    return max(0, ceil((check.expires_at - timezone.now()) / timedelta(days=1)))


def _investor_ref(user: User) -> str:
    profile, _ = InvestorProfile.objects.get_or_create(user=user)
    if profile.accreditation_ref is None:
        profile.accreditation_ref = uuid.uuid4()  # opaque: never the email or the name
        profile.save(update_fields=["accreditation_ref", "updated_at"])
    return str(profile.accreditation_ref)


def start(user: User, method: str) -> AccreditationCheck:
    _investor_only(user)
    eligibility.assert_financial_eligible(user)
    provider = providers.get(PROVIDER)
    if method not in provider.methods():
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"method": ["Choose a supported method."]}}
        )
    if AccreditationCheck.objects.filter(investor=user, status=Status.PENDING).exists():
        raise DomainError("accreditation_pending", "Your verification is still in progress.", 409)
    valid = current(user)
    left = _days_left(valid)
    if valid is not None and left is not None and left > RENEWAL_WINDOW_DAYS:
        raise DomainError("accreditation_current", "Your verification is still valid.", 409, {"days_left": left})
    result = provider.start_check(
        investor_ref=_investor_ref(user),
        method=method,
        return_url=f"{settings.FRONTEND_BASE_URL}/onboarding/accreditation?return=1",
        callback_url=f"{settings.API_BASE_URL}/api/v1/webhooks/accreditation",
    )
    try:
        with transaction.atomic():
            check = AccreditationCheck.objects.create(
                investor=user,
                provider=PROVIDER,
                method=method,
                provider_ref=result.provider_ref,
                redirect_url=result.redirect_url,
                started_at=timezone.now(),
            )
            audit.record(
                actor=user,
                action="accreditation.started",
                target_type="accreditation_check",
                target_id=check.pk,
                data={"check_id": str(check.pk), "investor_id": str(user.pk), "method": method},
            )
    except IntegrityError:
        raise DomainError("accreditation_pending", "Your verification is still in progress.", 409) from None
    return check


def apply_webhook(event: WebhookEvent) -> str:
    """Record a provider result. Returns `applied`, `duplicate`, `unknown_ref` or `ignored`; never raises for those."""
    with transaction.atomic():
        try:
            with transaction.atomic():
                record = AccreditationWebhookEvent.objects.create(
                    provider=PROVIDER, event_id=event.event_id, outcome="received"
                )
        except IntegrityError:
            return "duplicate"
        check = (
            AccreditationCheck.objects.select_for_update(no_key=True)
            .filter(provider=PROVIDER, provider_ref=event.provider_ref)
            .first()
        )
        if check is None:
            record.outcome = "unknown_ref"
            record.save(update_fields=["outcome"])
            return "unknown_ref"
        record.accreditation_check = check
        if check.status != Status.PENDING:
            record.outcome = "ignored"
            record.save(update_fields=["accreditation_check", "outcome"])
            return "ignored"
        now = timezone.now()
        investor_id = str(check.investor_id)
        if event.outcome == "verified":
            days = int(platform_settings.get("accreditation_valid_days"))
            check.status, check.verified_at, check.expires_at = Status.VERIFIED, now, now + timedelta(days=days)
            check.save()
            events.emit(
                "accreditation.verified",
                {"check_id": str(check.pk), "investor_id": investor_id, "expires_at": check.expires_at.isoformat()},
                dedupe_key=f"accreditation.verified:{check.pk}",
            )
            notify(
                check.investor_id,
                "accreditation.verified",
                body="You're verified as an accredited investor.",
                path="/onboarding/accreditation",
                dedupe_key=f"accreditation.verified:{check.pk}",
            )
        else:
            check.status = Status.REJECTED
            check.rejection_reason = (event.reason or "")[:300]
            check.save()
            events.emit(
                "accreditation.rejected",
                {"check_id": str(check.pk), "investor_id": investor_id},
                dedupe_key=f"accreditation.rejected:{check.pk}",
            )
            notify(
                check.investor_id,
                "accreditation.rejected",
                body="We couldn't verify you as an accredited investor. You can try again from your account.",
                path="/onboarding/accreditation",
                dedupe_key=f"accreditation.rejected:{check.pk}",
            )
        audit.record(
            actor=None,
            action="accreditation.result",
            target_type="accreditation_check",
            target_id=check.pk,
            data={
                "check_id": str(check.pk),
                "investor_id": investor_id,
                "method": check.method,
                "outcome": event.outcome,
            },
        )
        record.outcome = "applied"
        record.save(update_fields=["accreditation_check", "outcome"])
        return "applied"


def status_view(user: User) -> dict[str, Any]:
    _investor_only(user)
    valid = current(user)
    latest = valid or _latest(user)
    status = status_of(user)
    shown = latest if latest is not None else None
    if status == "pending":
        shown = _latest(user)
    left = _days_left(valid)
    return {
        "status": status,
        "method": shown.method if shown else None,
        "started_at": shown.started_at if shown else None,
        "verified_at": shown.verified_at if shown else None,
        "expires_at": shown.expires_at if shown else None,
        "reason": shown.rejection_reason if shown and status == "rejected" else "",
        "redirect_url": shown.redirect_url if shown and status == "pending" else None,
        "renewable": status in ("none", "rejected", "expired") or (left is not None and left <= RENEWAL_WINDOW_DAYS),
        "days_left": left,
        "methods": list(providers.get(PROVIDER).methods()),
    }


def me_extension(user: User) -> dict[str, Any]:
    return {"accreditation_status": status_of(user)} if user.role == Role.INVESTOR else {}


def run_expiry(now: datetime | None = None) -> dict[str, int]:
    """Hourly: one reminder 14 days before expiry, and `expired` once the date has passed."""
    now = now or timezone.now()
    reminded = expired = 0
    soon = AccreditationCheck.objects.filter(
        status=Status.VERIFIED,
        expires_at__gt=now,
        expires_at__lte=now + timedelta(days=RENEWAL_WINDOW_DAYS),
        expiry_reminder_sent_at__isnull=True,
    )
    for check in soon:
        assert check.expires_at is not None  # noqa: S101 - filtered above
        with transaction.atomic():
            notify(
                check.investor_id,
                "accreditation.expiring",
                body=(
                    f"Your accredited-investor verification expires on {check.expires_at:%B %d, %Y}. "
                    "Renew it so you can keep signing and funding."
                ),
                path="/onboarding/accreditation",
                dedupe_key=f"accreditation.expiring:{check.pk}",
            )
            events.emit(
                "accreditation.expiring",
                {"check_id": str(check.pk), "investor_id": str(check.investor_id)},
                dedupe_key=f"accreditation.expiring:{check.pk}",
            )
            check.expiry_reminder_sent_at = now
            check.save(update_fields=["expiry_reminder_sent_at", "updated_at"])
        reminded += 1
    for check in AccreditationCheck.objects.filter(status=Status.VERIFIED, expires_at__lte=now):
        with transaction.atomic():
            check.status = Status.EXPIRED
            check.save(update_fields=["status", "updated_at"])
            events.emit(
                "accreditation.expired",
                {"check_id": str(check.pk), "investor_id": str(check.investor_id)},
                dedupe_key=f"accreditation.expired:{check.pk}",
            )
            audit.record(
                actor=None,
                action="accreditation.expired",
                target_type="accreditation_check",
                target_id=check.pk,
                data={"check_id": str(check.pk), "investor_id": str(check.investor_id)},
            )
        expired += 1
    return {"reminded": reminded, "expired": expired}
