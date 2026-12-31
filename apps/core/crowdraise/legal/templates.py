"""The library of counsel-approved contract templates (LEGAL-F02).

Two kinds share one table. A structured template has numbered `clauses` and goes draft -> approved -> retired. A plain
one (`drafts.approve_template`) has only a `body` and is approved when it is made. Drafting uses either."""

import json
from datetime import date
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Max, QuerySet
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.files import storage
from crowdraise.legal import template_spec as spec
from crowdraise.legal.documents import digest
from crowdraise.legal.models import ContractTemplate
from crowdraise.platform.errors import DomainError

Status = ContractTemplate.Status
EDITABLE = ("title", "clauses", "required_terms", "governing_law")


def template_hash(template: ContractTemplate) -> str:
    """The hash of what counsel approved. A later edit in the database no longer matches it."""
    if not template.clauses:
        return digest(template.body.encode())
    content = {
        "clauses": template.clauses,
        "required_terms": template.required_terms,
        "governing_law": template.governing_law,
    }
    return digest(json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def is_intact(template: ContractTemplate) -> bool:
    body_matches = not template.clauses or template.body == spec.compose(template.clauses)
    return body_matches and template_hash(template) == template.text_hash


def problems(template: ContractTemplate) -> list[spec.Problem]:
    return spec.validate(template.clauses, template.required_terms) if template.clauses else []


def _next_version(key: str) -> int:
    return 1 + (ContractTemplate.objects.filter(key=key).aggregate(latest=Max("version"))["latest"] or 0)


def _audit(actor: User, action: str, row: ContractTemplate, before: str | None, reason: str | None = None) -> None:
    audit.record(
        actor=actor,
        action=action,
        target_type="contract_template",
        target_id=row.pk,
        data={"key": row.key, "version": row.version},
        before={"status": before} if before else None,
        after={"status": row.status},
        reason=reason,
    )


def _insert(actor: User, **fields: Any) -> ContractTemplate:
    try:
        with transaction.atomic():
            row = ContractTemplate.objects.create(
                version=_next_version(fields["key"]),
                body=spec.compose(fields["clauses"]),
                status=Status.DRAFT,
                created_by=actor,
                **fields,
            )
    except IntegrityError:
        raise DomainError("template_conflict", "Another change used this template version.", 409) from None
    _audit(actor, "legal.template_created", row, None)
    return row


def create(
    actor: User,
    *,
    key: str,
    title: str,
    instrument: str,
    clauses: list[dict[str, Any]],
    required_terms: list[str],
    governing_law: str = "Delaware",
) -> ContractTemplate:
    if ContractTemplate.objects.filter(key=key).exists():
        raise DomainError("template_key_exists", "This key exists. Add a new version to it instead.", 409)
    return _insert(
        actor,
        key=key,
        title=title,
        instrument=instrument,
        clauses=clauses,
        required_terms=required_terms,
        governing_law=governing_law,
    )


def get(template_id: UUID, *, lock: bool = False) -> ContractTemplate:
    rows = ContractTemplate.objects.select_for_update() if lock else ContractTemplate.objects.all()
    row = rows.filter(pk=template_id).first()
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    return row


def new_version(actor: User, template: ContractTemplate, changes: dict[str, Any] | None = None) -> ContractTemplate:
    if not template.clauses:
        raise DomainError("template_not_structured", "Create a structured template to replace this one.", 409)
    fields = {name: getattr(template, name) for name in EDITABLE} | (changes or {})
    return _insert(actor, key=template.key, instrument=template.instrument, **fields)


@transaction.atomic
def update_draft(actor: User, template_id: UUID, changes: dict[str, Any]) -> ContractTemplate:
    row = get(template_id, lock=True)
    if row.status != Status.DRAFT:
        raise DomainError("template_not_editable", "Only a draft can be edited. Create a new version.", 409)
    for name in EDITABLE:
        if name in changes:
            setattr(row, name, changes[name])
    row.body = spec.compose(row.clauses)
    row.save()
    _audit(actor, "legal.template_updated", row, Status.DRAFT)
    return row


@transaction.atomic
def approve(
    actor: User,
    template: ContractTemplate,
    *,
    counsel_name: str,
    counsel_firm: str,
    approved_at: date,
    approval_document_id: UUID,
    reason: str,
) -> ContractTemplate:
    row = get(template.pk, lock=True)
    if row.status != Status.DRAFT:
        raise DomainError("template_not_editable", "Only a draft can be approved.", 409)
    found = problems(row)
    if found:
        raise DomainError("template_invalid", "Fix the template before approving it.", 422, {"problems": found})
    if approved_at > timezone.localdate():
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"approved_at": ["Must not be in the future."]}}
        )
    evidence = storage.require_clean(approval_document_id, actor)
    if evidence.kind != "template_approval":
        raise DomainError("template_invalid", "Upload the counsel approval as a template approval file.", 422)
    active = ContractTemplate.objects.select_for_update().filter(instrument=row.instrument, status=Status.APPROVED)
    if active.exclude(key=row.key).exists():
        raise DomainError("instrument_template_exists", "Retire the active template before replacing it.", 409)
    # The new version of a key takes over from the old one. Contracts keep the version they were drafted from.
    active.update(status=Status.RETIRED, retired_at=timezone.now())
    row.status = Status.APPROVED
    row.counsel_name, row.counsel_firm, row.approved_at = counsel_name, counsel_firm, approved_at
    row.approval_document, row.approved_by = evidence, actor
    row.text_hash = template_hash(row)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        raise DomainError("instrument_template_exists", "Another template was just approved.", 409) from None
    _audit(actor, "legal.template_approved", row, Status.DRAFT, reason)
    return row


@transaction.atomic
def retire(actor: User, key: str, reason: str) -> None:
    """Every version of the key. It stops new use only: existing contracts keep their pinned version."""
    for row in ContractTemplate.objects.select_for_update().filter(key=key).exclude(status=Status.RETIRED):
        before = row.status
        row.status, row.retired_at = Status.RETIRED, timezone.now()
        row.save(update_fields=["status", "retired_at", "updated_at"])
        _audit(actor, "legal.template_retired", row, before, reason)


def approved_versions() -> QuerySet[ContractTemplate]:
    return ContractTemplate.objects.filter(status=Status.APPROVED).order_by("instrument")


def active_for(instrument: str | None) -> ContractTemplate | None:
    return approved_versions().filter(instrument=instrument).first()


def get_pinned(key: str, version: int) -> ContractTemplate | None:
    return ContractTemplate.objects.filter(key=key, version=version).first()


def template_terms(instrument: str | None) -> frozenset[str] | None:
    """The deal terms the active structured template can hold, or `None` when there is none (NEGO uses its defaults)."""
    template = active_for(instrument)
    if template is None or not template.clauses:
        return None
    return frozenset(spec.placed_keys(spec.tokens(template.body)))


def check_mapping(template: ContractTemplate, terms: dict[str, Any]) -> None:
    """Every agreed term has a place in the template, and every term the template needs was agreed."""
    if not template.clauses:
        return
    agreed = {key for key in spec.SUMMARY_TERM_KEYS if terms.get(key) not in (None, [], "")}
    unmapped = sorted(agreed - spec.placed_keys(spec.tokens(template.body)) - {"instrument"})
    if unmapped:
        raise DomainError(
            "unmapped_term", "The approved template has no place for some agreed terms.", 422, {"term_keys": unmapped}
        )
    missing = sorted(set(template.required_terms) - agreed)
    if missing:
        raise DomainError(
            "missing_required_term", "Agreed terms are missing.", 422, {"terms": missing, "term_keys": missing}
        )
