"""The permanent record of a signed deal (LEGAL-F10)."""

from typing import Any

from crowdraise.audit import services as audit
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.legal import constants as c
from crowdraise.legal.documents import digest
from crowdraise.legal.models import DealRecord, ESignEnvelope


def create_for(envelope: ESignEnvelope, document: Document) -> DealRecord:
    """Call it inside the completion transaction, so a contract is never signed without its record."""
    existing = DealRecord.objects.filter(contract_id=envelope.contract_id).first()
    if existing is not None:
        return existing
    contract, version = envelope.contract, envelope.version
    signatures = list(envelope.signatures.order_by("party"))
    if {row.party for row in signatures if row.status == "signed"} != {"founder", "investor"}:
        raise ValueError("A deal record needs both signatures.")
    signers = {"founder": contract.founder_id, "investor": contract.investor_id}
    template = version.template
    record = DealRecord.objects.create(
        contract=contract,
        deal_id=contract.deal_id,
        summary_version=contract.summary_version,
        contract_version=version.number,
        contract_version_sha256=version.sha256,
        summary_snapshot=contract.terms_snapshot,
        template={"key": template.key, "version": template.version, "text_hash": template.text_hash}
        if template
        else None,
        fees=contract.terms_snapshot.get("fees") or {},
        signed_pdf=document,
        signed_pdf_sha256=document.sha256,
        envelope_id=envelope.document_id or "",
        signature_record_ids=[str(row.pk) for row in signatures],
        signatures=[
            {
                "party": row.party,
                "signer_user_id": str(signers[row.party]),
                "signed_at": row.signed_at.isoformat().replace("+00:00", "Z") if row.signed_at else None,
            }
            for row in signatures
        ],
    )
    audit.record(
        actor=None,
        action="legal.deal_record_created",
        target_type="contract",
        target_id=contract.pk,
        data={"record_id": str(record.pk), "signed_pdf_sha256": record.signed_pdf_sha256},
    )
    return record


def verify(record: DealRecord) -> bool:
    """Whether the stored signed PDF is still the one that was recorded."""
    if digest(storage.read_bytes(record.signed_pdf)) == record.signed_pdf_sha256:
        return True
    audit.record(
        actor=None,
        action="legal.deal_record_mismatch",
        target_type="contract",
        target_id=record.contract_id,
        data={"record_id": str(record.pk)},
    )
    return False


def shape(record: DealRecord) -> dict[str, Any]:
    return {
        "id": record.pk,
        "contract_id": record.contract_id,
        "deal_id": record.deal_id,
        "summary_version": record.summary_version,
        "contract_version": record.contract_version,
        "contract_version_sha256": record.contract_version_sha256,
        "summary_snapshot": record.summary_snapshot,
        "template": record.template,
        "fees": record.fees,
        "signatures": [{"party": row["party"], "signed_at": row["signed_at"]} for row in record.signatures],
        "signed_pdf_sha256": record.signed_pdf_sha256,
        "envelope_id": record.envelope_id,
        "created_at": record.created_at,
        "immutable": True,
        "legal_disclaimer": True,
        "disclaimer": c.LEGAL_DISCLAIMER,
    }
