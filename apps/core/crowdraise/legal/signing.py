"""The signing transaction, embedded links, and verified webhook state updates."""

from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants, selectors, services
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.legal import drafts, fake_esign, review
from crowdraise.legal.boldsign import BoldSign, BoldSignPending, BoldSignRejected, WebhookEvent
from crowdraise.legal.documents import signer_name
from crowdraise.legal.models import ESignEnvelope, ESignWebhookEvent, SignatureRecord
from crowdraise.notifications import notify
from crowdraise.onboarding import eligibility
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers.errors import ProviderError, ProviderNotConfigured, ProviderUnavailable

STATUS = ESignEnvelope.Status
FAILURES = {"Declined": "declined", "Expired": "expired", "Revoked": "voided", "SendFailed": "send_failed"}
ENVIRONMENTS = {"Test": "sandbox", "Live": "live", "Fake": "fake"}


def configured(environment: str) -> BoldSign | fake_esign.FakeESign:
    if environment != settings.BOLDSIGN_ENVIRONMENT:
        raise ProviderNotConfigured("esign")
    if environment == "fake" and fake_esign.enabled():
        return fake_esign.FakeESign()
    if environment == "sandbox" and not (
        settings.DEBUG and settings.ENV != "production" and settings.PAYMENTS_PROVIDER_MODE == "fake"
    ):
        raise ProviderNotConfigured("esign")
    if environment not in ("sandbox", "live"):
        raise ProviderNotConfigured("esign")
    return BoldSign(settings.BOLDSIGN_API_KEY, settings.BOLDSIGN_REGION)


def notify_parties(contract: Contract, event: str, body: str, envelope_id: UUID) -> None:
    for user_id in (contract.founder_id, contract.investor_id):
        notify(
            user_id,
            event,
            body=body,
            path=f"/contracts/{contract.pk}/draft",
            dedupe_key=f"{event}:{envelope_id}:{user_id}",
        )


def send(user: User, contract_id: UUID) -> tuple[Contract, ESignEnvelope]:
    environment = settings.BOLDSIGN_ENVIRONMENT
    with transaction.atomic():
        contract = drafts.participant(user, contract_id, lock=True)
        drafts.require_draft(contract)
        version = drafts.latest(contract)
        if version is None:
            raise DomainError("draft_not_ready", "A verified draft is required.", 409)
        missing = {"founder", "investor"} - set(version.approvals.values_list("party", flat=True))
        if missing:
            raise DomainError(
                "not_approved", "Both parties must approve the draft.", 409, {"missing_parties": sorted(missing)}
            )
        pdf = drafts.verified_pdf(version)
        review.require_finished(version)
        eligibility.require_accreditation_check(contract.investor)
        signers = [(signer_name(party), party.email) for party in (contract.founder, contract.investor)]
        if environment == "sandbox" and any(email.rpartition("@")[2].lower() != "boldsign.dev" for _, email in signers):
            raise DomainError("sandbox_signer_required", "Use synthetic boldsign.dev accounts in the sandbox.", 422)
        provider = configured(environment)
        envelope = ESignEnvelope.objects.create(
            contract=contract,
            version=version,
            environment=environment,
            expires_at=timezone.now() + timedelta(days=14),
        )
        SignatureRecord.objects.bulk_create(
            [
                SignatureRecord(envelope=envelope, party=role, signer_email=email)
                for role, (_, email) in zip(("founder", "investor"), signers, strict=True)
            ]
        )
    # Persist the submission intent before sending. A lost response must not cause another upload.
    try:
        document_id = provider.send(str(envelope.pk), contract.title, pdf, signers)
    except BoldSignRejected:
        ESignEnvelope.objects.filter(pk=envelope.pk, status=STATUS.SUBMITTING).update(
            status=STATUS.FAILED,
            failure_reason="rejected",
        )
        raise DomainError("esign_provider_error", "BoldSign rejected the document.", 502) from None
    except ProviderError:
        raise ProviderUnavailable("esign") from None
    return _attach(envelope.pk, document_id, Actor.user(user))


@transaction.atomic
def _attach(envelope_id: UUID, document_id: str, actor: Actor) -> tuple[Contract, ESignEnvelope]:
    row = ESignEnvelope.objects.only("contract_id").get(pk=envelope_id)
    contract = Contract.objects.select_for_update().get(pk=row.contract_id)
    envelope = ESignEnvelope.objects.select_for_update().get(pk=envelope_id)
    if envelope.document_id == document_id:
        return contract, envelope
    if envelope.status != STATUS.SUBMITTING or contract.status != constants.DRAFT:
        raise DomainError("illegal_transition", "This signing request is no longer active.", 409)
    contract = services.transition(
        contract.pk,
        "send_for_signature",
        actor=actor,
        payload={"both_approved": True, "numeric_verification_passed": True},
        expected_status_version=contract.status_version,
    )
    contract.esign_envelope_id = document_id
    contract.save(update_fields=["esign_envelope_id"])
    envelope.document_id = document_id
    envelope.status = STATUS.SENT
    envelope.save(update_fields=["document_id", "status", "updated_at"])
    audit.record(
        actor=None,
        action="legal.sent_for_signature",
        target_type="contract",
        target_id=contract.pk,
        data={"envelope_id": document_id, "environment": envelope.environment},
    )
    notify_parties(contract, "contract.sent_for_signature", "Your investment agreement is ready to sign.", envelope.pk)
    return contract, envelope


def validate_return_url(url: str, contract_id: UUID) -> None:
    try:
        parsed = urlsplit(url)
        origin = urlsplit(settings.BOLDSIGN_RETURN_ORIGIN or settings.FRONTEND_BASE_URL)
        secure_web = (
            parsed.scheme == "https"
            and origin.scheme == "https"
            and parsed.hostname is not None
            and parsed.netloc.lower() == origin.netloc.lower()
            and not parsed.fragment
        )
        mobile = (
            parsed.scheme == "crowdraise"
            and parsed.netloc == "contracts"
            and parsed.path == f"/{contract_id}"
            and not parsed.fragment
        )
        # The local web app has no HTTPS. Only the fake provider ever returns to it.
        local_web = (
            fake_esign.enabled()
            and parsed.scheme == "http"
            and (parsed.scheme, parsed.netloc.lower()) == (origin.scheme, origin.netloc.lower())
            and not parsed.fragment
        )
        valid = (secure_web or local_web or mobile) and not parsed.username and not parsed.password
    except ValueError:
        valid = False
    if not valid:
        raise DomainError("invalid_return_url", "The signing return URL must belong to CrowdRaise.", 400)


def signing_link(user: User, contract_id: UUID, return_url: str) -> str:
    contract = drafts.participant(user, contract_id)
    validate_return_url(return_url, contract_id)
    if contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)
    if contract.status != constants.PENDING_SIGNATURES:
        raise DomainError("not_awaiting_signature", "The contract is not awaiting signatures.", 409)
    envelope = ESignEnvelope.objects.filter(contract=contract, status=STATUS.SENT).first()
    if envelope is None or envelope.document_id is None or envelope.expires_at <= timezone.now():
        raise DomainError("not_awaiting_signature", "The signing request is closed.", 409)
    signer = envelope.signatures.get(party=selectors.party_of(user, contract))
    if signer.status not in ("sent", "viewed"):
        raise DomainError("already_signed", "This signature is already recorded.", 409)
    eligibility.require_accreditation_check(user)
    try:
        return configured(envelope.environment).link(envelope.document_id, signer.signer_email, return_url)
    except BoldSignPending:
        raise ProviderUnavailable("esign", retry_after=3) from None
    except ProviderError:
        raise DomainError("esign_provider_error", "BoldSign could not issue a signing link.", 502) from None


def signature_summary(envelope: ESignEnvelope | None) -> list[dict[str, Any]]:
    if envelope is None:
        return []
    return [
        {"party": record.party, "status": record.status, "signed_at": record.signed_at}
        for record in envelope.signatures.order_by("party").only("party", "status", "signed_at")
    ]


def fail_locked(contract: Contract, envelope: ESignEnvelope, reason: str) -> None:
    services.transition(
        contract.pk,
        "envelope_failed",
        actor=Actor.system(),
        payload={"envelope_id": envelope.document_id, "outcome": "voided" if reason == "send_failed" else reason},
    )
    envelope.status = STATUS.FAILED
    envelope.failure_reason = reason
    envelope.save(update_fields=["status", "failure_reason", "updated_at"])


def begin_finalize(envelope: ESignEnvelope, occurred_at: datetime) -> None:
    from crowdraise.legal.tasks import finalize

    envelope.signatures.exclude(status="signed").update(status="signed", signed_at=occurred_at)
    envelope.status = STATUS.FINALIZING
    envelope.completed_at = occurred_at
    envelope.save(update_fields=["status", "completed_at", "updated_at"])
    transaction.on_commit(lambda: finalize.delay(str(envelope.pk)), robust=True)


def _webhook_signer(envelope: ESignEnvelope, event: WebhookEvent) -> SignatureRecord | None:
    if not event.signer_id:
        return None
    for signer in envelope.signatures.all():
        if signer.provider_signer_id == event.signer_id or (
            not signer.provider_signer_id and signer.signer_email.lower() == event.signer_email.lower()
        ):
            return signer
    return None


@transaction.atomic
def apply_event(event: WebhookEvent) -> str:
    environment = ENVIRONMENTS.get(event.environment)
    if not environment or environment != settings.BOLDSIGN_ENVIRONMENT:
        return "ignored"
    row = ESignEnvelope.objects.filter(document_id=event.document_id, environment=environment).first()
    if row is None:
        try:
            reference = UUID(event.submission_reference)
        except (ValueError, TypeError, AttributeError):
            return "ignored"
        row = ESignEnvelope.objects.filter(pk=reference, environment=environment, status=STATUS.SUBMITTING).first()
        if row is None:
            return "ignored"
        _attach(row.pk, event.document_id, Actor.system())
    contract = Contract.objects.select_for_update().get(pk=row.contract_id)
    envelope = ESignEnvelope.objects.select_for_update().get(pk=row.pk)
    _, created = ESignWebhookEvent.objects.get_or_create(
        event_id=event.id, defaults={"envelope": envelope, "kind": event.kind}
    )
    if not created:
        return "duplicate"
    if contract.status != constants.PENDING_SIGNATURES or envelope.status != STATUS.SENT:
        return "ignored"
    if envelope.provider_confirmed_at is None:
        envelope.provider_confirmed_at = event.occurred_at
        envelope.save(update_fields=["provider_confirmed_at", "updated_at"])
    if event.kind == "Sent":
        return "processed"
    if event.kind == "Completed":
        begin_finalize(envelope, event.occurred_at)
    elif event.kind in FAILURES or event.kind in ("Viewed", "Signed"):
        signer = _webhook_signer(envelope, event)
        if signer is not None and signer.status != "signed":
            signer.provider_signer_id = event.signer_id
            if event.kind == "Signed":
                signer.status = "signed"
                signer.signed_at = event.occurred_at
            elif event.kind == "Viewed":
                signer.status = "viewed"
            elif event.kind == "Declined":
                signer.status = "declined"
            signer.save(update_fields=["status", "signed_at", "provider_signer_id", "updated_at"])
        if event.kind in FAILURES:
            fail_locked(contract, envelope, FAILURES[event.kind])
    else:
        return "ignored"
    return "processed"
