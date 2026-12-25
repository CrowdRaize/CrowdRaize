"""KYC decisions and the review queue (ONBD-F07)."""

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts import status as accounts
from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.audit.pii import assert_no_pii
from crowdraise.notifications import notify
from crowdraise.onboarding import wizard
from crowdraise.onboarding.models import VerificationCase
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

DECISIONS = ("approve", "reject", "request_document")
KINDS = ("id_front", "id_back", "selfie")
REASON_MIN, REASON_MAX = 10, 500
QUEUE_STATUSES = (VerificationCase.Status.AUTO_PASSED, VerificationCase.Status.NEEDS_REVIEW)
NOTICE_AFTER_BUSINESS_DAYS = 3
AUTO_REASON = "Automatic approval: all checks passed"

ConflictChecker = Callable[[User, User], bool]
_conflict_checkers: list[ConflictChecker] = []


def register_conflict_checker(fn: ConflictChecker) -> None:
    """`fn(admin, applicant) -> True` blocks the decision (for example a connected account); ADMN registers one."""
    if fn not in _conflict_checkers:
        _conflict_checkers.append(fn)


def open_queue_count() -> int:
    return VerificationCase.objects.filter(status__in=QUEUE_STATUSES).count()


def _invalid(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _clean_reason(reason: Any) -> str:
    text = reason.strip() if isinstance(reason, str) else ""
    if not REASON_MIN <= len(text) <= REASON_MAX:
        raise _invalid("reason", f"Use {REASON_MIN} to {REASON_MAX} characters.")
    try:
        assert_no_pii(text)
    except ValueError:
        raise _invalid("reason", "Don't include email addresses or other people's details.") from None
    return text


def _clean_kinds(kinds: Any) -> list[str]:
    if not isinstance(kinds, list) or not 1 <= len(set(kinds)) <= 3 or not set(kinds) <= set(KINDS):
        raise _invalid("kinds", f"Choose 1 to 3 of: {', '.join(KINDS)}.")
    return [k for k in KINDS if k in kinds]


def decide(
    case_id: Any,
    *,
    admin: User | None,
    decision: str,
    reason: Any,
    kinds: Any = None,
) -> VerificationCase:
    """Approve, reject or ask for another document. `admin=None` is the system (automatic approval)."""
    if decision not in DECISIONS:
        raise _invalid("decision", f"Choose one of: {', '.join(DECISIONS)}.")
    text = _clean_reason(reason)
    wanted = _clean_kinds(kinds) if decision == "request_document" else None
    try:
        uuid.UUID(str(case_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    with transaction.atomic():
        case = VerificationCase.objects.select_for_update().select_related("user").filter(pk=case_id).first()
        if case is None:
            raise DomainError("not_found", "Not found.", 404)
        if case.status not in QUEUE_STATUSES:
            raise DomainError("invalid_case_state", "This case can't be decided now.", 409, {"status": case.status})
        user = case.user
        if admin is not None and (admin.pk == user.pk or any(checker(admin, user) for checker in _conflict_checkers)):
            raise DomainError("conflict_of_interest", "You can't decide this case.", 403)
        before = case.status
        if decision == "approve":
            _approve(case, admin, text)
        elif decision == "reject":
            _reject(case, admin, text)
        else:
            assert wanted is not None  # noqa: S101 - validated above
            _request(case, admin, text, wanted)
        after: dict[str, Any] = {"status": case.status, "decision": decision}
        if wanted:
            after["kinds"] = wanted
        audit.record(
            actor=admin,
            action="verification.decided",
            target_type="verification_case",
            target_id=case.pk,
            before={"status": before},
            after=after,
            reason=text,
        )
    return case


def _finish(case: VerificationCase, admin: User | None, status: str) -> None:
    case.status = status
    case.reviewer = admin
    case.decided_at = timezone.now()


def _approve(case: VerificationCase, admin: User | None, reason: str) -> None:
    _finish(case, admin, VerificationCase.Status.APPROVED)
    case.save()
    if case.user.status != UserStatus.ACTIVE:
        accounts.set_status(case.user, UserStatus.ACTIVE, actor=admin, reason=reason)
    events.emit(
        "verification.approved",
        {"case_id": str(case.pk), "user_id": str(case.user_id)},
        dedupe_key=f"verification.approved:{case.pk}",
    )
    notify(
        case.user_id,
        "verification.approved",
        body="Your identity is verified. Welcome to CrowdRaise.",
        path="/onboarding/status",
        dedupe_key=f"verification.approved:{case.pk}",
    )


def _reject(case: VerificationCase, admin: User | None, reason: str) -> None:
    _finish(case, admin, VerificationCase.Status.REJECTED)
    case.reason = reason
    case.save()
    accounts.set_status(case.user, UserStatus.REJECTED, actor=admin, reason=reason, verification_review=True)
    wizard.mark_step(case.user, "identity", "pending")
    events.emit(
        "verification.rejected",
        {"case_id": str(case.pk), "user_id": str(case.user_id)},
        dedupe_key=f"verification.rejected:{case.pk}",
    )
    notify(
        case.user_id,
        "verification.rejected",
        body=f"We couldn't verify your identity. Reason: {reason} You can upload new documents and try again.",
        path="/onboarding/status",
        dedupe_key=f"verification.rejected:{case.pk}",
    )


def _request(case: VerificationCase, admin: User | None, reason: str, kinds: list[str]) -> None:
    case.status = VerificationCase.Status.DOCUMENT_REQUESTED
    case.reviewer = admin
    case.reason = reason
    case.requested_documents = kinds
    case.save()
    wizard.mark_step(case.user, "identity", "pending")
    count = len(case.superseded_documents)
    if case.user.status == UserStatus.ACTIVE:
        accounts.set_status(
            case.user, UserStatus.PENDING_VERIFICATION, actor=admin, reason=reason, verification_review=True
        )
    events.emit(
        "verification.document_requested",
        {"case_id": str(case.pk), "user_id": str(case.user_id), "kinds": kinds},
        dedupe_key=f"verification.document_requested:{case.pk}:{count}",
    )
    notify(
        case.user_id,
        "verification.document_requested",
        body=f"We need another document: {reason}",
        path="/onboarding/identity",
        dedupe_key=f"verification.document_requested:{case.pk}:{count}",
    )


def maybe_auto_approve(case: VerificationCase) -> None:
    """Approve at once when `VERIFICATION_AUTO_APPROVE` is on and every automatic check passed (D-8). Off by default."""
    from crowdraise.onboarding.identity import runner

    if runner.auto_approve_enabled() and case.status == VerificationCase.Status.AUTO_PASSED:
        decide(case.pk, admin=None, decision="approve", reason=AUTO_REASON)


# --- the three-business-day notice ---------------------------------------------------------------------------------


def business_days_between(start: datetime, end: datetime) -> int:
    """Full Monday-to-Friday days from `start` to `end` (UTC, no holiday calendar)."""
    if end <= start:
        return 0
    count = 0
    day = start.date()
    while day < end.date():
        day += timedelta(days=1)
        if day.weekday() < 5:
            count += 1
    if count and end.time() < start.time() and end.weekday() < 5:
        count -= 1  # today is a business day but not yet a full one
    return count


def notify_pending_reviews(now: datetime | None = None) -> int:
    """One 'still in review' notice per queue entry once a case has waited three business days."""
    now = now or timezone.now()
    sent = 0
    due = VerificationCase.objects.filter(
        status__in=QUEUE_STATUSES, pending_notice_sent_at__isnull=True, queued_at__isnull=False
    ).select_related("user")
    for case in due:
        assert case.queued_at is not None  # noqa: S101 - filtered above
        if business_days_between(case.queued_at, now) < NOTICE_AFTER_BUSINESS_DAYS:
            continue
        with transaction.atomic():
            notify(
                case.user_id,
                "verification.review_pending",
                body=(
                    "Your verification is taking longer than usual. We haven't forgotten you and will update you soon."
                ),
                path="/onboarding/status",
                dedupe_key=f"verification.review_pending:{case.pk}:{case.queued_at.isoformat()}",
            )
            case.pending_notice_sent_at = now
            case.save(update_fields=["pending_notice_sent_at", "updated_at"])
        sent += 1
    return sent
