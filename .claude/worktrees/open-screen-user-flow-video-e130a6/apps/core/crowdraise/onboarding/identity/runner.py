"""Decide which checks may run and turn their results into a case status (ONBD-F06)."""

from datetime import date
from decimal import Decimal

import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.onboarding.identity import CHECK_NAMES, CheckOutcome, CheckResult, non_ai
from crowdraise.onboarding.models import PersonalDetails, VerificationCase
from crowdraise.platform import providers
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.providers import ProviderError, ProviderNotConfigured, ProviderUnavailable

logger = structlog.get_logger(__name__)

PROVIDER = "identity_check"


def _bytes(case: VerificationCase, kind: str) -> bytes:
    return storage.read_bytes(Document.objects.get(pk=case.documents[kind]))


def _ai_allowed() -> tuple[bool, object | None]:
    """The provider, if its images may be sent to it. A provider that sends images to an AI needs the zero-retention
    agreement on record (module rule 13); a missing or unreachable provider means the non-AI path."""
    try:
        provider = providers.get(PROVIDER)
    except (ProviderNotConfigured, KeyError):
        return False, None
    if provider.sends_images_to_ai and not platform_settings.get("KYC_AI_ZERO_RETENTION_AGREEMENT"):
        return False, provider
    return True, provider


def _date_of_birth(case: VerificationCase) -> date | None:
    value = PersonalDetails.objects.filter(user_id=case.user_id).values_list("date_of_birth", flat=True).first()
    return date.fromisoformat(value) if value else None


def _evaluate(case: VerificationCase) -> tuple[CheckResult, str]:
    front, back = _bytes(case, "id_front"), _bytes(case, "id_back")
    allowed, provider = _ai_allowed()
    born = _date_of_birth(case)
    if allowed and provider is not None and born is not None:
        try:
            result = provider.check(  # type: ignore[attr-defined]
                id_front=front,
                id_back=back,
                selfie=_bytes(case, "selfie"),
                document_type=case.id_document_type,
                full_name=case.user.full_name,
                date_of_birth=born,
            )
            return result, VerificationCase.CheckMode.AI_PROVIDER
        except (ProviderError, ProviderUnavailable, ProviderNotConfigured, TimeoutError):
            logger.warning("kyc.provider_failed", case_id=str(case.pk))
    return non_ai.run(
        id_front=front, id_back=back, document_type=case.id_document_type
    ), VerificationCase.CheckMode.NON_AI


def decide_status(result: CheckResult, threshold: Decimal) -> tuple[str, Decimal | None]:
    scores = [Decimal(str(o.score)) for o in result.checks.values() if o.score is not None]
    confidence = min(scores).quantize(Decimal("0.001")) if scores else None
    passed = all(result.checks.get(n, CheckOutcome("uncertain")).result == "pass" for n in CHECK_NAMES)
    if passed and all(score >= threshold for score in scores):
        return VerificationCase.Status.AUTO_PASSED, confidence
    return VerificationCase.Status.NEEDS_REVIEW, confidence


def run_checks(case_id: str) -> VerificationCase | None:
    """Run the checks of a `submitted` case once; anything else is left alone (idempotent)."""
    case = VerificationCase.objects.select_related("user").filter(pk=case_id).first()
    if case is None or case.status != VerificationCase.Status.SUBMITTED:
        return None
    result, mode = _evaluate(case)
    threshold: Decimal = platform_settings.get("kyc_confidence_threshold")
    status, confidence = decide_status(result, threshold)
    if mode == VerificationCase.CheckMode.NON_AI:
        status = VerificationCase.Status.NEEDS_REVIEW  # without a reader or a face model nothing can auto-pass
    with transaction.atomic():
        locked = VerificationCase.objects.select_for_update().get(pk=case.pk)
        if locked.status != VerificationCase.Status.SUBMITTED:
            return None
        locked.checks = {n: {"result": o.result, "score": o.score} for n, o in result.checks.items()}
        locked.confidence = confidence
        locked.check_mode = mode
        locked.status = status
        locked.queued_at = timezone.now()
        locked.pending_notice_sent_at = None
        locked.save()
    from crowdraise.onboarding import kyc

    kyc.maybe_auto_approve(locked)
    return locked


def auto_approve_enabled() -> bool:
    return bool(settings.VERIFICATION_AUTO_APPROVE)
