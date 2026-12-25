"""Read models for the KYC console (ONBD-F07): queue items and case detail."""

from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.request import Request

from crowdraise.accounts.models import User
from crowdraise.onboarding import kyc, profiles
from crowdraise.onboarding.models import CVExtraction, PersonalDetails, VerificationCase
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError

ALL_STATUSES = tuple(VerificationCase.Status.values)


def statuses_from(request: Request) -> list[str]:
    raw = request.query_params.get("status", "")
    wanted = [s.strip() for s in raw.split(",") if s.strip()] or [s.value for s in kyc.QUEUE_STATUSES]
    unknown = [s for s in wanted if s not in ALL_STATUSES]
    if unknown:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"status": [f"Unknown: {unknown[0]}."]}}
        )
    return wanted


def ordering_for(statuses: list[str]) -> tuple[str, ...]:
    queue = {s.value for s in kyc.QUEUE_STATUSES}
    if set(statuses) <= queue:
        return ("queued_at", "id")  # oldest in the queue first
    if set(statuses) <= {"approved", "rejected"}:
        return ("-decided_at", "-id")
    return ("-created_at", "-id")


def get_case(case_id: Any) -> VerificationCase:
    try:
        case = VerificationCase.objects.select_related("user", "reviewer").filter(pk=case_id).first()
    except (ValueError, TypeError, ValidationError):  # a malformed id is a 404, never a 500
        case = None
    if case is None:
        raise DomainError("not_found", "Not found.", 404)
    return case


def _state(user: User) -> str:
    return PersonalDetails.objects.filter(user=user).values_list("state", flat=True).first() or ""


def _summary(checks: dict[str, Any]) -> dict[str, int]:
    counts = {"pass": 0, "fail": 0, "uncertain": 0}
    for outcome in checks.values():
        counts[outcome.get("result", "uncertain")] += 1
    return counts


def _waiting(case: VerificationCase) -> int | None:
    return kyc.business_days_between(case.queued_at, timezone.now()) if case.queued_at else None


def list_item(case: VerificationCase) -> dict[str, Any]:
    user = case.user
    return {
        "id": str(case.pk),
        "user": {
            "id": str(user.pk),
            "full_name": user.full_name,
            "role": user.role,
            "country": user.country,
            "state": _state(user),
        },
        "status": case.status,
        "attempt": case.attempt,
        "id_document_type": case.id_document_type,
        "check_mode": case.check_mode,
        "confidence": str(case.confidence) if case.confidence is not None else None,
        "checks_summary": _summary(case.checks),
        "queued_at": case.queued_at,
        "created_at": case.created_at,
        "business_days_waiting": _waiting(case),
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def detail(case: VerificationCase) -> dict[str, Any]:
    user = case.user
    view = profiles.get_profile(user)
    profile = {k: v for k, v in view.profile.items() if k != "phone"}
    details = PersonalDetails.objects.filter(user=user).first()
    extraction = CVExtraction.objects.filter(user=user).order_by("-created_at").first()
    history = VerificationCase.objects.filter(user=user).exclude(pk=case.pk).order_by("attempt")
    return {
        "id": str(case.pk),
        "status": case.status,
        "attempt": case.attempt,
        "id_document_type": case.id_document_type,
        "check_mode": case.check_mode,
        "checks": case.checks,
        "confidence": str(case.confidence) if case.confidence is not None else None,
        "threshold": str(platform_settings.get("kyc_confidence_threshold")),
        "reason": case.reason,
        "requested_documents": case.requested_documents,
        "reviewer": {"id": str(case.reviewer_id)} if case.reviewer_id else None,
        "decided_at": case.decided_at,
        "queued_at": case.queued_at,
        "pending_notice_sent_at": case.pending_notice_sent_at,
        "images_deleted_at": case.images_deleted_at,
        "documents": {
            kind: {
                "id": case.documents.get(kind),
                "available": bool(case.documents.get(kind)) and not case.images_deleted_at,
            }
            for kind in kyc.KINDS
        },
        "applicant": {
            "id": str(user.pk),
            "full_name": user.full_name,
            "role": user.role,
            "status": user.status,
            "country": user.country,
            "state": details.state if details else "",
            "date_of_birth": details.date_of_birth
            if details
            else None,  # shown because the check compares it to the ID
            "profile": profile,
        },
        "cv": (
            {
                "latest_extraction_status": extraction.status,
                "applied_fields": sorted(extraction.accepted_fields),
            }
            if extraction
            else None
        ),
        "history": [
            {"id": str(h.pk), "attempt": h.attempt, "status": h.status, "reason": h.reason, "decided_at": h.decided_at}
            for h in history
        ],
    }
