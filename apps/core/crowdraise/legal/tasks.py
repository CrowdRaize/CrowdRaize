from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from crowdraise.contracts import constants, services
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.legal import records, signing
from crowdraise.legal.models import ESignEnvelope
from crowdraise.platform.providers.errors import ProviderError, ProviderNotConfigured, ProviderUnavailable

STATUS = ESignEnvelope.Status


@shared_task(
    name="legal.finalize_envelope", autoretry_for=(ProviderError, ProviderUnavailable), retry_backoff=60, max_retries=6
)
def finalize(envelope_id: str) -> None:
    candidate = ESignEnvelope.objects.filter(pk=envelope_id, status=STATUS.FINALIZING).first()
    if candidate is None or candidate.document_id is None:
        return
    provider = signing.configured(candidate.environment)
    content = provider.download(candidate.document_id) if candidate.signed_document_id is None else None
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(pk=candidate.contract_id)
        envelope = ESignEnvelope.objects.select_for_update().get(pk=envelope_id)
        if envelope.status != STATUS.FINALIZING or contract.status != constants.PENDING_SIGNATURES:
            return
        signed_pdf = envelope.signed_document
        if signed_pdf is None:
            if content is None:
                raise ProviderError("The signed document was not fetched.")
            envelope.signed_document = storage.put_bytes(
                contract.founder,
                "signed_contract",
                f"contract-{contract.pk}-signed.pdf",
                content,
                "application/pdf",
            )
            envelope.save(update_fields=["signed_document", "updated_at"])
        elif signed_pdf.scan_status == Document.ScanStatus.CLEAN:
            services.transition(
                contract.pk,
                "envelope_completed",
                actor=Actor.system(),
                payload={"envelope_id": envelope.document_id, "signed_pdf_sha256": signed_pdf.sha256},
            )
            records.create_for(envelope, signed_pdf)
            envelope.status = STATUS.COMPLETED
            envelope.save(update_fields=["status", "updated_at"])
            signing.notify_parties(contract, "contract.signed", "Both parties have signed the agreement.", envelope.pk)
            return
        elif signed_pdf.scan_status != Document.ScanStatus.PENDING:
            return
        transaction.on_commit(lambda: finalize.apply_async((envelope_id,), countdown=15), robust=True)


@shared_task(name="legal.reconcile_envelopes")
def reconcile() -> None:
    due = timezone.now() - timedelta(minutes=5)
    for row in ESignEnvelope.objects.filter(status=STATUS.FINALIZING, updated_at__lt=due).values_list("pk", flat=True):
        finalize.delay(str(row))
    envelopes = ESignEnvelope.objects.filter(status=STATUS.SENT, expires_at__lt=due).exclude(document_id=None)
    for envelope in envelopes.iterator():
        document_id = envelope.document_id
        if document_id is None or envelope.provider_confirmed_at is None:
            continue
        try:
            provider = signing.configured(envelope.environment)
            remote_status = provider.properties(document_id).get("status")
            if remote_status == "InProgress":
                provider.revoke(document_id)
                remote_status = "Expired"
        except (ProviderError, ProviderUnavailable, ProviderNotConfigured):
            continue
        reason = signing.FAILURES.get(remote_status) if isinstance(remote_status, str) else None
        if remote_status != "Completed" and reason is None:
            continue
        with transaction.atomic():
            contract = Contract.objects.select_for_update().get(pk=envelope.contract_id)
            locked = ESignEnvelope.objects.select_for_update().get(pk=envelope.pk)
            if locked.status == STATUS.SENT and contract.status == constants.PENDING_SIGNATURES:
                if remote_status == "Completed":
                    signing.begin_finalize(locked, timezone.now())
                elif reason is not None:
                    signing.fail_locked(contract, locked, reason)
