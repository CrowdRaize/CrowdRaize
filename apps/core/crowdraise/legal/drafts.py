import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import jsonschema
import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from crowdraise import deals, events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants, selectors, services
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.deals.models import DealMessage, DealOffer
from crowdraise.deals.offers import format_pct
from crowdraise.files import storage
from crowdraise.legal import free_text, limits, review, templates, verification
from crowdraise.legal.constants import DRAFTS_PER_DAY
from crowdraise.legal.documents import (
    DISCLAIMER,
    REVIEWED_DISCLAIMER,
    build_deterministic_clauses,
    digest,
    render_clauses_text,
    render_pdf,
    render_text,
    signer_name,
    validate_template,
)
from crowdraise.legal.models import (
    ContractApproval,
    ContractChangeRequest,
    ContractTemplate,
    ContractVersion,
    ESignEnvelope,
)
from crowdraise.notifications import notify
from crowdraise.platform import ai, money, rt, settings_service
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

ALLOWED_CLAUSE_CATEGORIES = frozenset(
    {"parties", "investment", "equity", "milestones", "governance", "negotiated", "cooling_off", "legal", "custom"}
)
MAX_CLAUSES = 30


@transaction.atomic
def approve_template(
    user: User,
    *,
    key: str,
    title: str,
    instrument: str,
    body: str,
    counsel_name: str,
    counsel_firm: str,
    approved_at: date,
    approval_document_id: UUID,
    reason: str,
) -> ContractTemplate:
    validate_template(body)
    evidence = storage.require_clean(approval_document_id, user)
    if evidence.kind != "template_approval" or approved_at > timezone.localdate():
        raise DomainError("template_invalid", "A valid counsel approval record is required.", 422)
    version = ContractTemplate.objects.filter(key=key).aggregate(latest=Max("version"))["latest"] or 0
    if templates.active_for(instrument) is not None:
        raise DomainError("instrument_template_exists", "Retire the active template before replacing it.", 409)
    try:
        with transaction.atomic():
            row = ContractTemplate.objects.create(
                key=key,
                version=version + 1,
                instrument=instrument,
                title=title,
                body=body,
                status=ContractTemplate.Status.APPROVED,
                created_by=user,
                counsel_name=counsel_name,
                counsel_firm=counsel_firm,
                approved_at=approved_at,
                approval_document=evidence,
                approved_by=user,
                text_hash=digest(body.encode()),
            )
    except IntegrityError:
        raise DomainError(
            "template_conflict", "Another approval used this template version or instrument.", 409
        ) from None
    audit.record(
        actor=user,
        action="legal.template_approved",
        target_type="contract_template",
        target_id=row.pk,
        data={"version": row.version},
        reason=reason,
    )
    return row


@transaction.atomic
def retire_template(user: User, template_id: UUID, reason: str) -> None:
    templates.retire(user, templates.get(template_id).key, reason)


def participant(user: User, contract_id: UUID, *, lock: bool = False) -> Contract:
    contract = selectors.for_participant(user, contract_id, allow_admin=False)
    if lock:
        return (
            Contract.objects.select_related("founder", "investor", "startup", "deal")
            .select_for_update(of=("self",))
            .get(pk=contract.pk)
        )
    return contract


def require_draft(contract: Contract) -> None:
    if contract.status != constants.DRAFT:
        raise DomainError("illegal_transition", "The contract is no longer a draft.", 409)
    if ESignEnvelope.objects.filter(contract=contract, status=ESignEnvelope.Status.SUBMITTING).exists():
        raise DomainError("esign_submission_unconfirmed", "A signing submission is still unconfirmed.", 409)
    if contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)


def latest(contract: Contract) -> ContractVersion | None:
    return (
        ContractVersion.objects.select_related("template", "pdf_document", "created_by", "contract")
        .filter(contract=contract, superseded_at=None)
        .order_by("-number")
        .first()
    )


def _disclaimer_for(version: ContractVersion) -> str:
    if version.template is not None and version.draft_source == ContractVersion.DraftSource.TEMPLATE_APPROVED:
        return DISCLAIMER
    if version.legal_review_status == ContractVersion.ReviewStatus.LEGALLY_REVIEWED_FINAL:
        return REVIEWED_DISCLAIMER
    return DISCLAIMER


def verified_pdf(version: ContractVersion) -> bytes:
    """Check the version again from the database, not from its stored results, and return its PDF."""
    numbers = verification.verify_numbers(version.contract.terms_snapshot, version.content, [])
    if not numbers["passed"]:
        raise DomainError(
            "numeric_mismatch",
            "The contract text does not match the agreed numbers.",
            422,
            {"mismatches": numbers["mismatches"]},
        )
    if version.template is not None and version.draft_source == ContractVersion.DraftSource.TEMPLATE_APPROVED:
        if not templates.is_intact(version.template):
            raise DomainError("template_diff", "The approved template has changed.", 422)
        regenerated = _render_template(version.contract, version.template, version.free_text)
        if regenerated != version.content:
            raise DomainError(
                "template_diff",
                "The draft no longer matches the approved template and deal.",
                422,
                {"differences": verification.diff_text(regenerated, version.content)["differences"]},
            )
    else:
        regenerated = version.content
    pdf = storage.read_bytes(version.pdf_document)
    if (
        digest(pdf) != version.pdf_sha256
        or digest(render_pdf(version.contract.title, regenerated, disclaimer=_disclaimer_for(version)))
        != version.pdf_sha256
    ):
        raise DomainError("pdf_integrity_failed", "The draft PDF could not be verified.", 422)
    return pdf


def _transcript_for(contract: Contract) -> list[dict[str, Any]]:
    rows = DealMessage.objects.filter(
        deal_id=contract.deal_id,
        moderation_hidden_at__isnull=True,
    ).order_by("seq")[:200]
    return [
        {
            "seq": m.seq,
            "sender": m.sender_kind,
            "body": m.body[:1000],
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


def _rejected_offers_for(contract: Contract) -> list[dict[str, Any]]:
    rows = DealOffer.objects.filter(
        deal_id=contract.deal_id,
        status__in=(DealOffer.Status.REJECTED, DealOffer.Status.COUNTERED, DealOffer.Status.SUPERSEDED),
    ).order_by("version")
    return [
        {
            "version": o.version,
            "status": o.status,
            "investment_amount_minor": o.investment_amount_minor,
            "equity_pct": format_pct(o.equity_pct),
            "note": o.note,
        }
        for o in rows
    ]


def _exact_accepted_equity(contract: Contract) -> str | None:
    accepted = (
        DealOffer.objects.filter(deal_id=contract.deal_id, status=DealOffer.Status.ACCEPTED)
        .order_by("-version")
        .first()
    )
    return format_pct(accepted.equity_pct) if accepted is not None else None


def _try_ai_clauses(
    contract: Contract,
    transcript: list[dict[str, Any]],
    rejected_offers: list[dict[str, Any]],
    exact_equity_pct: str | None,
    *,
    previous: ContractVersion | None = None,
    issues: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]] | None:
    """Ask the AI gateway to draft structured clauses from final agreed terms & transcript. Returns None on fallback."""
    if os.environ.get("PROVIDER_LLM", getattr(settings, "PROVIDER_MODE", "fake")) == "fake":
        return None
    try:
        schema = json.loads((Path(settings.SCHEMAS_DIR) / "ai" / "contract_draft.v1.json").read_text())
        agreed_terms = dict(contract.terms_snapshot)
        if exact_equity_pct is not None:
            agreed_terms["exact_agreed_equity_pct"] = exact_equity_pct
        amount_minor = agreed_terms.get("investment_amount")
        amount_formatted = (
            money.format(amount_minor, contract.currency) if isinstance(amount_minor, int) else str(amount_minor)
        )
        parties = {
            "founder_name": signer_name(contract.founder),
            "investor_name": signer_name(contract.investor),
            "startup_name": contract.startup.name,
            "legal_entity_name": contract.startup.legal_entity_name or contract.startup.name,
            "entity_state": contract.startup.entity_state or agreed_terms.get("governing_law") or "DE",
            "industry": contract.startup.industry,
            "stage": contract.startup.stage,
            "formatted_investment_amount": amount_formatted,
        }
        blocks = [
            {"source": "agreed_terms", "content": json.dumps(agreed_terms)},
            {"source": "parties", "content": json.dumps(parties)},
            {"source": "negotiation_transcript", "content": json.dumps(transcript[-80:])},
            {"source": "rejected_or_superseded_offers", "content": json.dumps(rejected_offers)},
        ]
        if previous is not None:
            blocks.append({"source": "previous_clauses", "content": json.dumps(previous.clauses)})
            blocks.append({"source": "review_issues", "content": json.dumps(issues)})
        result = ai.structured(
            "contract_draft_generate",
            "contract_draft_generate",
            "v1" if previous is None else "v2",
            "ai/contract_draft.v1",
            user=None,
            input={},
            data_blocks=blocks,
        )
        jsonschema.Draft202012Validator(schema).validate(result.output)
        raw_clauses = result.output.get("clauses")
        if not isinstance(raw_clauses, list) or len(raw_clauses) < 4:
            return None
        cleaned = _validate_clauses(raw_clauses)
        # Sanity check: ensure the agreed investment amount appears in the drafted clauses
        joined = " ".join(c["body"] for c in cleaned)
        dollars = str(amount_minor // 100) if isinstance(amount_minor, int) else ""
        if dollars and dollars not in joined.replace(",", ""):
            logger.warning("legal.ai_draft_missing_amount", contract_id=str(contract.pk))
            return None
        return cleaned
    except Exception as exc:
        logger.warning("legal.ai_draft_fallback", contract_id=str(contract.pk), error=type(exc).__name__)
        return None


def _slug_clause_id(raw: Any, fallback_index: int) -> str:
    text = re.sub(r"[^a-z0-9_-]+", "-", str(raw or "").strip().lower()).strip("-")
    return text[:64] if text else f"clause-{fallback_index}"


def _validate_clauses(raw_clauses: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_clauses, list) or not 1 <= len(raw_clauses) <= MAX_CLAUSES:
        raise DomainError(
            "invalid_clauses",
            f"A contract must contain between 1 and {MAX_CLAUSES} clauses.",
            422,
            {"fields": {"clauses": [f"Provide 1 to {MAX_CLAUSES} clauses."]}},
        )
    seen_ids: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_clauses, start=1):
        if not isinstance(item, dict):
            raise DomainError("invalid_clauses", f"Clause {idx} must be an object.", 422)
        title = str(item.get("title") or "").strip()
        body = str(item.get("body") or "").strip()
        if not 2 <= len(title) <= 160:
            raise DomainError(
                "invalid_clauses",
                f"Clause {idx} title must be 2 to 160 characters.",
                422,
                {"fields": {"clauses": [f"Clause {idx} title must be 2 to 160 characters."]}},
            )
        if not 5 <= len(body) <= 5000:
            raise DomainError(
                "invalid_clauses",
                f"Clause {idx} body must be 5 to 5,000 characters.",
                422,
                {"fields": {"clauses": [f"Clause {idx} body must be 5 to 5,000 characters."]}},
            )
        cid = _slug_clause_id(item.get("id") or title, idx)
        while cid in seen_ids:
            cid = f"{cid[:58]}-{idx}"
        seen_ids.add(cid)
        cat = str(item.get("category") or "custom").strip().lower()
        if cat not in ALLOWED_CLAUSE_CATEGORIES:
            cat = "custom"
        cleaned.append({"id": cid, "title": title, "category": cat, "body": body})
    return cleaned


_KIND_CATEGORY = {
    "parties": "parties",
    "investment_terms": "investment",
    "funding_schedule": "investment",
    "milestones_schedule": "milestones",
}


def _render_template(contract: Contract, template: ContractTemplate, free_values: dict[str, str]) -> str:
    return render_text(contract, template.body, free_values if template.clauses else None)


def _clauses_from_template(
    contract: Contract, template: ContractTemplate, free_values: dict[str, str]
) -> list[dict[str, Any]]:
    if template.clauses:
        return [
            {
                "id": f"{clause['kind']}-{clause['number']}".replace("_", "-"),
                "title": f"{clause['number']}. {clause['heading']}",
                "category": _KIND_CATEGORY.get(clause["kind"], "legal"),
                "body": render_text(contract, clause["body"], free_values, with_summary=False),
                "ai_written": bool(clause.get("free_text_keys")),
            }
            for clause in template.clauses
        ]
    rendered = render_text(contract, template.body)
    paragraphs = [p.strip() for p in rendered.split("\n\n") if p.strip()]
    clauses = []
    for idx, para in enumerate(paragraphs, start=1):
        lines = para.splitlines()
        title = lines[0][:140] if len(lines) > 1 else f"Section {idx}"
        body = "\n".join(lines[1:]).strip() if len(lines) > 1 else para
        clauses.append({"id": f"section-{idx}", "title": title, "category": "legal", "body": body or para})
    return clauses or build_deterministic_clauses(contract, [])


def _notify_dashboard(contract: Contract, reason: str) -> None:
    from crowdraise.dashboards import cache as dash_cache

    rt.publish(f"contract:{contract.pk}", "contract.draft_updated", {"contract_id": str(contract.pk), "reason": reason})
    for role, uid in (("founder", contract.founder_id), ("investor", contract.investor_id)):
        dash_cache.invalidate(role, uid)
        rt.publish(f"dashboard:{uid}", "dashboard.invalidate", {"reason": reason})


def _checks(
    contract: Contract,
    content: str,
    clauses: list[dict[str, Any]],
    template: ContractTemplate | None,
    free_values: dict[str, str],
) -> dict[str, Any]:
    """The code checks and the hash stored with a new version (LEGAL-F04)."""
    exact = _exact_accepted_equity(contract)
    canonical = json.dumps(
        {"title": contract.title, "content": content, "clauses": clauses},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return {
        "sha256": digest(canonical.encode()),
        "numeric_check": verification.verify_numbers(
            contract.terms_snapshot, content, clauses, extra_pct=[exact] if exact is not None else []
        ),
        "template_diff": verification.diff_text(_render_template(contract, template, free_values), content)
        if template
        else None,
    }


@transaction.atomic
def create_draft(user: User, contract_id: UUID, *, regenerate: bool = False) -> ContractVersion:
    contract = participant(user, contract_id, lock=True)
    require_draft(contract)
    existing = latest(contract)
    if existing and not regenerate:
        return existing
    generated = (
        ContractVersion.objects.filter(contract=contract, draft_round=1, created_at__gte=limits.day_start())
        .exclude(draft_source=ContractVersion.DraftSource.MANUAL_EDIT)
        .count()
    )
    limits.require_below(generated, DRAFTS_PER_DAY, "This contract has reached today's limit of generated drafts.")

    transcript = _transcript_for(contract)
    exact_equity = _exact_accepted_equity(contract)
    template = templates.active_for(contract.terms_snapshot["instrument"])
    free_values: dict[str, str] = {}
    # In `template_only` mode a new draft comes from the template too: only counsel's text may be used.
    template_only = settings_service.get("LEGAL_DRAFTING_MODE") == "template_only"

    if template is not None and (template_only or not regenerate):
        if not templates.is_intact(template):
            raise DomainError("template_diff", "The approved template has changed.", 422)
        templates.check_mapping(template, contract.terms_snapshot)
        free_values = free_text.write(contract, template, user)
        content = _render_template(contract, template, free_values)
        clauses = _clauses_from_template(contract, template, free_values)
        draft_source = ContractVersion.DraftSource.TEMPLATE_APPROVED
        ai_generated = False
        review_status = ContractVersion.ReviewStatus.LEGALLY_REVIEWED_DRAFT
        change_summary = f"Generated from counsel-approved template {template.key} v{template.version}."
    else:
        rejected = _rejected_offers_for(contract)
        ai_clauses = _try_ai_clauses(contract, transcript, rejected, exact_equity)
        if ai_clauses is not None:
            clauses = ai_clauses
            draft_source = ContractVersion.DraftSource.AI_GENERATED
            ai_generated = True
            change_summary = (
                f"AI-generated draft from mutually agreed terms and {len(transcript)} deal room message(s)."
            )
        else:
            clauses = build_deterministic_clauses(contract, transcript, exact_equity_pct=exact_equity)
            draft_source = ContractVersion.DraftSource.STRUCTURED_DRAFT
            ai_generated = True
            change_summary = (
                f"Auto-generated draft from mutually agreed terms and {len(transcript)} deal room message(s)."
            )
        content = render_clauses_text(contract, clauses, ai_generated=ai_generated)
        review_status = ContractVersion.ReviewStatus.UNREVIEWED_AI_DRAFT
        template = None

    pdf = render_pdf(contract.title, content, disclaimer=DISCLAIMER)
    now = timezone.now()
    if existing is not None:
        existing.superseded_at = now
        existing.save(update_fields=["superseded_at", "updated_at"])

    number = 1 + (ContractVersion.objects.filter(contract=contract).aggregate(latest=Max("number"))["latest"] or 0)
    document = storage.put_bytes(
        contract.founder, "contract_pdf", f"contract-{contract.pk}-{number}.pdf", pdf, "application/pdf"
    )
    row = ContractVersion.objects.create(
        contract=contract,
        number=number,
        template=template,
        content=content,
        clauses=clauses,
        draft_source=draft_source,
        ai_generated=ai_generated,
        legal_review_status=review_status,
        change_summary=change_summary,
        created_by=user,
        transcript_message_count=len(transcript),
        pdf_document=document,
        pdf_sha256=digest(pdf),
        checks_completed_at=now,
        free_text=free_values,
        **_checks(contract, content, clauses, template, free_values),
    )
    Contract.objects.filter(pk=contract.pk).update(
        version=number,
        clauses=clauses,
        review_report={},
        template_key=template.key if template else "ai_generated",
        template_version=template.version if template else None,
    )
    audit.record(
        actor=user,
        action="legal.draft_generated",
        target_type="contract",
        target_id=contract.pk,
        data={"version": number, "draft_source": draft_source, "ai_generated": ai_generated},
    )
    review.start(row, user)
    _notify_dashboard(contract, "contract_draft_generated")
    return row


@transaction.atomic
def update_clauses(
    user: User,
    contract_id: UUID,
    *,
    clauses: list[dict[str, Any]],
    change_summary: str = "",
) -> ContractVersion:
    """Edit/add/remove clauses on a DRAFT contract. Always creates a new version and invalidates prior approvals."""
    contract = participant(user, contract_id, lock=True)
    require_draft(contract)
    cleaned = _validate_clauses(clauses)
    party = selectors.party_of(user, contract)
    existing = latest(contract)
    had_approvals = existing is not None and existing.approvals.exists()

    now = timezone.now()
    if existing is not None:
        existing.superseded_at = now
        existing.save(update_fields=["superseded_at", "updated_at"])

    number = 1 + (ContractVersion.objects.filter(contract=contract).aggregate(latest=Max("number"))["latest"] or 0)
    summary_text = str(change_summary or "").strip()[:500] or f"Clauses updated by {party}."
    if had_approvals:
        summary_text = f"{summary_text} (Prior approvals reset; renewed mutual approval required.)"

    content = render_clauses_text(contract, cleaned, ai_generated=False)
    pdf = render_pdf(contract.title, content, disclaimer=DISCLAIMER)
    document = storage.put_bytes(
        contract.founder, "contract_pdf", f"contract-{contract.pk}-{number}.pdf", pdf, "application/pdf"
    )
    row = ContractVersion.objects.create(
        contract=contract,
        number=number,
        template=None,
        content=content,
        clauses=cleaned,
        draft_source=ContractVersion.DraftSource.MANUAL_EDIT,
        ai_generated=False,
        legal_review_status=ContractVersion.ReviewStatus.PARTY_EDITED_DRAFT,
        change_summary=summary_text,
        created_by=user,
        transcript_message_count=existing.transcript_message_count if existing else 0,
        finalized_at=None,
        pdf_document=document,
        pdf_sha256=digest(pdf),
        checks_completed_at=now,
        **_checks(contract, content, cleaned, None, {}),
    )
    Contract.objects.filter(pk=contract.pk).update(version=number, clauses=cleaned, review_report={})
    audit.record(
        actor=user,
        action="legal.draft_clauses_updated",
        target_type="contract",
        target_id=contract.pk,
        data={"version": number, "party": party, "clause_count": len(cleaned), "approvals_reset": had_approvals},
        reason=summary_text,
    )
    notify(
        selectors.counterpart(user, contract).pk,
        "contract.draft_ready",
        body=f"{str(party).capitalize()} updated contract clauses (v{number}). Renewed approval is required.",
        path=f"/contracts/{contract.pk}",
        dedupe_key=f"legal.clauses:{contract.pk}:v{number}",
    )
    review.start(row, user)
    _notify_dashboard(contract, "contract_clauses_updated")
    return row


def redraft(version: ContractVersion, issues: list[dict[str, Any]]) -> ContractVersion | None:
    """One automatic second round for an AI draft whose review failed (LEGAL-F03). `None` leaves the draft as it is:
    the AI gave no usable text, or a party has acted on this version in the meantime."""
    contract = Contract.objects.select_related("founder", "investor", "startup", "deal").get(pk=version.contract_id)
    clauses = _try_ai_clauses(
        contract,
        _transcript_for(contract),
        _rejected_offers_for(contract),
        _exact_accepted_equity(contract),
        previous=version,
        issues=issues,
    )
    if clauses is None:
        return None
    content = render_clauses_text(contract, clauses, ai_generated=True)
    checks = _checks(contract, content, clauses, None, {})
    if not checks["numeric_check"]["passed"]:
        return None
    pdf = render_pdf(contract.title, content, disclaimer=DISCLAIMER)
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(pk=contract.pk)
        current = latest(contract)
        if current is None or current.pk != version.pk or contract.status != constants.DRAFT or contract.on_hold:
            return None
        if current.approvals.exists():
            return None
        now = timezone.now()
        current.superseded_at = now
        current.save(update_fields=["superseded_at", "updated_at"])
        number = current.number + 1
        row = ContractVersion.objects.create(
            contract=contract,
            number=number,
            content=content,
            clauses=clauses,
            draft_source=ContractVersion.DraftSource.AI_GENERATED,
            draft_round=2,
            ai_generated=True,
            legal_review_status=ContractVersion.ReviewStatus.UNREVIEWED_AI_DRAFT,
            change_summary=f"Second AI draft. It addresses {len(issues)} issue(s) from the AI review.",
            created_by=current.created_by,
            transcript_message_count=current.transcript_message_count,
            pdf_document=storage.put_bytes(
                contract.founder, "contract_pdf", f"contract-{contract.pk}-{number}.pdf", pdf, "application/pdf"
            ),
            pdf_sha256=digest(pdf),
            checks_completed_at=now,
            **checks,
        )
        Contract.objects.filter(pk=contract.pk).update(version=number, clauses=clauses, review_report={})
        audit.record(
            actor=None,
            action="legal.draft_generated",
            target_type="contract",
            target_id=contract.pk,
            data={"version": number, "draft_source": row.draft_source, "ai_generated": True, "round": 2},
        )
        review.start(row, current.created_by or contract.founder)
        _notify_dashboard(contract, "contract_draft_generated")
    return row


def return_to_negotiation(
    contract: Contract, version: ContractVersion | None, *, actor: User, engine_actor: Actor, reason: str
) -> ContractChangeRequest | None:
    """Cancel the draft contract and reopen its deal. Call it in a transaction, with the contract row locked."""
    services.transition(contract.pk, "cancel", actor=engine_actor, payload={"reason": "request_changes"})
    deals.reopen_for_changes(contract.deal, actor=actor, reason=reason)
    events.emit(
        "contract.changes_requested",
        {
            "contract_id": str(contract.pk),
            "deal_id": str(contract.deal_id),
            "party": selectors.party_of(actor, contract) or "admin",
        },
        dedupe_key=f"contract.changes_requested:{contract.pk}",
    )
    if version is None:
        return None
    version.superseded_at = timezone.now()
    version.save(update_fields=["superseded_at", "updated_at"])
    return ContractChangeRequest.objects.create(version=version, requested_by=actor, reason=reason)


@transaction.atomic
def decide(
    user: User,
    contract_id: UUID,
    number: int,
    pdf_sha256: str,
    *,
    reason: str = "",
) -> ContractVersion:
    contract = participant(user, contract_id, lock=True)
    require_draft(contract)
    version = latest(contract)
    if version is None or version.number != number or version.pdf_sha256 != pdf_sha256:
        raise DomainError("draft_version_conflict", "Review the current draft before responding.", 409)
    party = selectors.party_of(user, contract)
    if not reason:
        verified_pdf(version)
        review.require_not_failed(version)
        ContractApproval.objects.get_or_create(version=version, party=party, defaults={"approved_by": user})
        approved_parties = set(version.approvals.values_list("party", flat=True))
        if {"founder", "investor"} <= approved_parties:
            version.legal_review_status = (
                ContractVersion.ReviewStatus.LEGALLY_REVIEWED_FINAL
                if version.template is not None
                and version.draft_source == ContractVersion.DraftSource.TEMPLATE_APPROVED
                else ContractVersion.ReviewStatus.MUTUALLY_APPROVED
            )
            version.finalized_at = timezone.now()
            version.save(update_fields=["legal_review_status", "finalized_at", "updated_at"])
            notify(
                selectors.counterpart(user, contract).pk,
                "contract.state_changed",
                body=f"Both parties approved Contract v{version.number}. The draft is ready for execution.",
                path=f"/contracts/{contract.pk}",
                dedupe_key=f"legal.approved_both:{version.pk}",
            )
        else:
            notify(
                selectors.counterpart(user, contract).pk,
                "contract.approved",
                body=f"{str(party).capitalize()} approved Contract v{version.number}. Your approval is needed.",
                path=f"/contracts/{contract.pk}",
                dedupe_key=f"legal.approved:{version.pk}:{party}",
            )
        events.emit(
            "contract.approved",
            {"contract_id": str(contract.pk), "version": version.number, "party": party},
            dedupe_key=f"contract.approved:{version.pk}:{party}",
        )
        rt.publish(
            f"contract:{contract.pk}",
            "contract.approvals",
            {
                "version": version.number,
                "founder_approved": "founder" in approved_parties,
                "investor_approved": "investor" in approved_parties,
            },
        )
        action = "legal.draft_approved"
    else:
        return_to_negotiation(
            contract, version, actor=user, engine_actor=Actor.user(user), reason=reason
        )
        notify(
            selectors.counterpart(user, contract).pk,
            "contract.changes_requested",
            body=f"{str(party).capitalize()} requested contract changes: {reason[:300]}",
            path=f"/deals/{contract.deal_id}",
            dedupe_key=f"legal.changes:{contract.pk}",
        )
        action = "legal.draft_changes_requested"
    audit.record(
        actor=user,
        action=action,
        target_type="contract",
        target_id=contract.pk,
        data={"version": number, "party": party},
    )
    _notify_dashboard(contract, action)
    return version


def version_shape(version: ContractVersion) -> dict[str, Any]:
    approvals_qs = list(version.approvals.select_related("approved_by").order_by("party"))
    approval_parties = [a.party for a in approvals_qs]
    contract = version.contract
    earlier = ContractApproval.objects.filter(version__contract=contract, version__number__lt=version.number)
    reset = set(earlier.values_list("party", flat=True)) - set(approval_parties)
    return {
        "version": version.number,
        "content": version.content,
        "clauses": version.clauses or [],
        "draft_source": version.draft_source,
        "ai_generated": version.ai_generated,
        "legal_review_status": version.legal_review_status,
        "is_legally_reviewed": version.legal_review_status
        in (
            ContractVersion.ReviewStatus.LEGALLY_REVIEWED_DRAFT,
            ContractVersion.ReviewStatus.LEGALLY_REVIEWED_FINAL,
        ),
        "is_mutually_approved": {"founder", "investor"} <= set(approval_parties) and version.superseded_at is None,
        "change_summary": version.change_summary,
        "created_by": (
            {"id": str(version.created_by_id), "full_name": signer_name(version.created_by)}
            if version.created_by is not None
            else None
        ),
        "created_at": version.created_at.isoformat().replace("+00:00", "Z"),
        "superseded_at": version.superseded_at.isoformat().replace("+00:00", "Z") if version.superseded_at else None,
        "finalized_at": version.finalized_at.isoformat().replace("+00:00", "Z") if version.finalized_at else None,
        "transcript_message_count": version.transcript_message_count,
        "pdf_sha256": version.pdf_sha256,
        "sha256": version.sha256,
        "numeric_check": version.numeric_check,
        "template_diff": version.template_diff,
        "checks_complete": version.review_report is not None,
        "review_report": review.counts(version.review_report),
        "hold": {"active": contract.on_hold, "source": contract.hold_source or None},
        "approvals_reset_for": sorted(reset),
        "legal_disclaimer": True,
        "disclaimer": DISCLAIMER,
        "scan_status": version.pdf_document.scan_status,
        "approvals": approval_parties,
        "approval_details": [
            {
                "party": a.party,
                "approved_by_name": signer_name(a.approved_by),
                "approved_at": a.created_at.isoformat().replace("+00:00", "Z"),
            }
            for a in approvals_qs
        ],
    }


def list_versions(user: User, contract_id: UUID) -> list[dict[str, Any]]:
    contract = selectors.for_participant(user, contract_id, allow_admin=True)
    rows = (
        ContractVersion.objects.select_related("pdf_document", "created_by", "template", "contract")
        .prefetch_related("approvals__approved_by")
        .filter(contract=contract)
        .order_by("-number")
    )
    return [version_shape(r) for r in rows]
