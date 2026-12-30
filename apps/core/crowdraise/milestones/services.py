"""Milestones: creation from the signed terms (MILE-F01) and evidence submission (MILE-F02)."""

import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise import contracts, disputes, events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.contracts.transitions import Actor
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.funding import alerts
from crowdraise.milestones import constants as c
from crowdraise.milestones.models import Milestone
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)


class InvalidSchedule(ValueError):
    """The signed milestone terms cannot be turned into milestone rows (module rule 9)."""


def _end_of_day(value: Any) -> datetime:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return datetime.combine(day, time(23, 59, 59), tzinfo=UTC)


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _entered_awaiting_funding_at(contract: Contract) -> datetime:
    row = (
        ContractTransition.objects.filter(contract=contract, to_status=cc.AWAITING_FUNDING)
        .order_by("-status_version")
        .values_list("created_at", flat=True)
        .first()
    )
    return row or timezone.now()


def plan(contract: Contract) -> list[dict[str, Any]]:
    """The milestone rows for `contract` (not saved). Raises `InvalidSchedule` when the terms do not add up."""
    terms = contract.terms_snapshot or {}
    total = terms.get("investment_amount")
    if not _positive_int(total):
        raise InvalidSchedule("investment_amount missing or not a positive integer")
    raw = terms.get("milestones") or []
    if not raw:
        # MILE-A2: a lump-sum deal may carry no milestones; one milestone then releases the whole investment.
        if contract.term_end_date is not None:
            due = _end_of_day(contract.term_end_date)
        else:
            due = _entered_awaiting_funding_at(contract) + timedelta(days=c.DEFAULT_DUE_DAYS)
        return [
            {"seq": 1, "title": c.FULL_RELEASE_TITLE, "description": "", "release_amount_minor": total, "due_at": due}
        ]
    rows: list[dict[str, Any]] = []
    try:
        for item in sorted(raw, key=lambda m: int(m["seq"])):
            amount = item["release_amount"]
            if not _positive_int(amount):
                raise InvalidSchedule(f"milestone {item['seq']} release amount is not a positive integer")
            rows.append(
                {
                    "seq": int(item["seq"]),
                    "title": str(item["title"])[: c.TITLE_MAX],
                    "description": str(item.get("description") or "")[: c.DESCRIPTION_MAX],
                    "release_amount_minor": amount,
                    "due_at": _end_of_day(item["due_date"]),
                }
            )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, InvalidSchedule):
            raise
        raise InvalidSchedule(f"milestone list is malformed: {exc}") from None
    seqs = [r["seq"] for r in rows]
    if len(set(seqs)) != len(seqs) or not all(1 <= s <= c.MAX_SEQ for s in seqs):
        raise InvalidSchedule("milestone numbers repeat or are out of range")
    for previous, row in zip(rows, rows[1:], strict=False):
        if row["due_at"] <= previous["due_at"]:
            raise InvalidSchedule(f"milestone {row['seq']} is not due after milestone {previous['seq']}")
    if sum(r["release_amount_minor"] for r in rows) != total:
        raise InvalidSchedule("milestone release amounts do not add up to investment_amount")
    return rows


def create_for_contract(contract_id: UUID) -> list[Milestone]:
    """Create the contract's milestones once (idempotent): the existing rows when there are some, an empty list when
    the terms are invalid (the contract is then held and admins alerted; nothing is written)."""
    with transaction.atomic():
        contract = Contract.objects.select_for_update(no_key=True).get(pk=contract_id)
        existing = list(Milestone.objects.filter(contract=contract).order_by("seq"))
        if existing:
            return existing
        try:
            rows = plan(contract)
        except InvalidSchedule as exc:
            _flag_invalid(contract, str(exc))
            return []
        created = Milestone.objects.bulk_create(
            [Milestone(contract=contract, currency=contract.currency, **row) for row in rows]
        )
        audit.record(
            actor=None,
            action="milestones.created",
            target_type="contract",
            target_id=contract.pk,
            data={"count": len(created), "total_minor": sum(m.release_amount_minor for m in created)},
        )
        events.emit(
            "milestones.created",
            {"contract_id": str(contract.pk), "count": len(created)},
            dedupe_key=f"milestones.created:{contract.pk}",
        )
    logger.info("milestones.created", extra={"contract_id": str(contract_id), "count": len(created)})
    return created


def _flag_invalid(contract: Contract, problem: str) -> None:
    contracts.set_hold(
        contract, source=c.HOLD_SOURCE, reason=c.SCHEDULE_INVALID_REASON, actor=Actor.system("milestones")
    )
    audit.record(
        actor=None,
        action="milestones.schedule_invalid",
        target_type="contract",
        target_id=contract.pk,
        data={"problem": problem},
    )
    alerts.notify_admins(
        "milestone.schedule_invalid",
        body="A signed contract's milestone schedule does not match its investment amount. It is on hold until "
        "reviewed.",
        payload={"contract_id": str(contract.pk), "problem": problem},
        area=c.ADMIN_ALERT_AREA,
        path=f"/admin/contracts/{contract.pk}",
        dedupe_key=f"milestones.schedule_invalid:{contract.pk}",
    )
    logger.warning("milestones.schedule_invalid", extra={"contract_id": str(contract.pk), "problem": problem})


# --- MILE-F02: evidence submission --------------------------------------------------------------------------------


def _invalid(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Some fields are invalid.", 400, {"fields": {field: [message]}})


def _clean_text(text: Any) -> str:
    value = text.strip() if isinstance(text, str) else ""
    if not c.EVIDENCE_TEXT_MIN <= len(value) <= c.EVIDENCE_TEXT_MAX:
        raise _invalid("text", f"Enter {c.EVIDENCE_TEXT_MIN} to {c.EVIDENCE_TEXT_MAX} characters.")
    return value


def _evidence_documents(document_ids: Any, founder: User) -> list[Document]:
    """0-10 distinct, clean `milestone_evidence` documents the founder owns, in the order given."""
    if document_ids is None:
        return []
    if not isinstance(document_ids, list | tuple):
        raise _invalid("document_ids", "Send a list of document ids.")
    if len(document_ids) > c.EVIDENCE_MAX_DOCUMENTS:
        raise _invalid("document_ids", f"Attach at most {c.EVIDENCE_MAX_DOCUMENTS} documents.")
    try:
        ids = [UUID(str(value)) for value in document_ids]
    except ValueError:
        raise _invalid("document_ids", "Every document id must be a UUID.") from None
    if len(set(ids)) != len(ids):
        raise _invalid("document_ids", "A document is listed more than once.")
    documents = []
    for document_id in ids:
        try:
            document = storage.require_clean(document_id, founder)
        except DomainError as exc:
            reason = "is not scanned clean yet" if exc.code == "file_not_ready" else "was not found"
            raise _invalid("document_ids", f"Document {document_id} {reason}.") from None
        if document.owner_id != founder.pk or document.kind != c.EVIDENCE_KIND:
            raise _invalid("document_ids", f"Document {document_id} is not milestone evidence you uploaded.")
        documents.append(document)
    return documents


def _check_can_submit(contract: Contract, milestone: Milestone, user: User) -> None:
    party = contracts.party_of(user, contract)
    if party == "investor":
        raise DomainError("forbidden_role", "Only the founder can submit milestone evidence.", 403)
    if party != "founder":
        raise DomainError("not_found", "Not found.", 404)
    if contract.status != cc.ACTIVE:
        raise DomainError("contract_not_active", "Evidence can only be submitted while the contract is active.", 409)
    if contract.on_hold:
        raise DomainError("contract_on_hold", "This contract is on hold.", 409)
    if disputes.has_open_contract_dispute(contract.pk):
        raise DomainError("dispute_open", "This contract has an open dispute.", 409)
    if milestone.status not in c.SUBMITTABLE:
        raise DomainError(
            "invalid_status_transition",
            "This milestone can't take evidence now.",
            409,
            {"status": milestone.status},
        )


def submit(milestone_id: Any, founder: User, *, text: Any, document_ids: Any) -> Milestone:
    """The founder submits evidence that a milestone is done; the investor's review window starts (module rule 1)."""
    try:
        pk = UUID(str(milestone_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    with transaction.atomic():
        # Contract row first, then the milestone (lock order shared with F03/F05).
        contract = Contract.objects.select_for_update(no_key=True, of=("self",)).filter(milestones__pk=pk).first()
        if contract is None:
            raise DomainError("not_found", "Not found.", 404)
        milestone = Milestone.objects.select_for_update(no_key=True).get(pk=pk)
        milestone.contract = contract
        _check_can_submit(contract, milestone, founder)
        value = _clean_text(text)
        documents = _evidence_documents(document_ids, founder)
        now = timezone.now()
        milestone.status = c.SUBMITTED
        milestone.evidence = {"text": value, "documents": [str(d.pk) for d in documents]}
        milestone.submitted_at = now
        milestone.review_deadline_at = now + timedelta(days=settings.MILESTONE_REVIEW_DAYS)
        milestone.decided_by = None
        milestone.decided_at = None
        milestone.decision_reason = ""
        milestone.save(
            update_fields=[
                "status",
                "evidence",
                "submitted_at",
                "review_deadline_at",
                "decided_by",
                "decided_at",
                "decision_reason",
                "updated_at",
            ]
        )
        audit.record(
            actor=founder,
            action="milestone.submitted",
            target_type="milestone",
            target_id=milestone.pk,
            data={"milestone_id": str(milestone.pk), "document_count": len(documents)},
        )
        events.emit(
            "milestone.submitted",
            {"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq},
            dedupe_key=f"milestone.submitted:{milestone.pk}:{now.isoformat()}",
        )
        notify(
            contract.investor_id,
            "milestone.submitted",
            body=f"The founder submitted evidence for milestone {milestone.seq}, {milestone.title}. Please review it "
            f"within {settings.MILESTONE_REVIEW_DAYS} days.",
            payload={"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq},
            path=f"/contracts/{contract.pk}?tab=milestones",
            dedupe_key=f"milestone.submitted:{milestone.pk}:{now.isoformat()}",
        )
    logger.info(
        "milestone.submitted",
        extra={"milestone_id": str(milestone.pk), "document_count": len(documents)},
    )
    return milestone


def investor_can_read_evidence(user: User, document: Document) -> bool:
    """File access rule for `milestone_evidence`: the investor of a contract whose milestone lists the document, or an
    admin with contracts or disputes. (The founder reads it as owner.)"""
    from crowdraise.auth.models import effective_permissions
    from crowdraise.auth.permissions import admin_profile_of

    if Milestone.objects.filter(
        contract__investor_id=user.pk, evidence__documents__contains=[str(document.pk)]
    ).exists():
        return True
    profile = admin_profile_of(user)
    return (
        profile is not None
        and profile.deactivated_at is None
        and bool(effective_permissions(profile) & c.EVIDENCE_ADMIN_AREAS)
    )


# --- MILE-F03: approval, rejection and escalation -----------------------------------------------------------------


def _lock(milestone_id: Any) -> tuple[Contract, Milestone]:
    """Contract row first, then the milestone (the module's lock order); 404 when there is no such milestone."""
    try:
        pk = UUID(str(milestone_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    contract = Contract.objects.select_for_update(no_key=True, of=("self",)).filter(milestones__pk=pk).first()
    if contract is None:
        raise DomainError("not_found", "Not found.", 404)
    milestone = Milestone.objects.select_for_update(no_key=True).get(pk=pk)
    milestone.contract = contract
    return contract, milestone


def _clean_reason(reason: Any, *, required: bool) -> str:
    value = reason.strip() if isinstance(reason, str) else ""
    if not value and not required:
        return ""
    if not c.REASON_MIN <= len(value) <= c.REASON_MAX:
        raise _invalid("reason", f"Enter {c.REASON_MIN} to {c.REASON_MAX} characters.")
    return value


def _status_conflict(milestone: Milestone) -> DomainError:
    return DomainError(
        "invalid_status_transition", "This milestone can't be decided now.", 409, {"status": milestone.status}
    )


def _check_can_decide(contract: Contract, milestone: Milestone, user: User, *, as_admin: bool, now: datetime) -> None:
    if as_admin:
        overdue = (
            milestone.status == c.SUBMITTED
            and milestone.review_deadline_at is not None
            and milestone.review_deadline_at <= now
        )
        if milestone.status != c.ESCALATED and not overdue:
            raise _status_conflict(milestone)
    else:
        party = contracts.party_of(user, contract)
        if party == "founder":
            raise DomainError("forbidden_role", "Only the investor can decide on milestone evidence.", 403)
        if party != "investor":
            raise DomainError("not_found", "Not found.", 404)
        if milestone.status == c.ESCALATED:
            raise DomainError("milestone_escalated", "An Admin is deciding this milestone now.", 409)
        if milestone.status != c.SUBMITTED:
            raise _status_conflict(milestone)
    if contract.status != cc.ACTIVE:
        raise DomainError("contract_not_active", "Milestones can only be decided while the contract is active.", 409)
    if disputes.has_open_contract_dispute(contract.pk):
        raise DomainError("dispute_open", "This contract has an open dispute.", 409)


def decide(
    milestone_id: Any, actor_user: User, *, decision: Any, reason: Any = None, as_admin: bool = False
) -> Milestone:
    """The investor (or, once escalated, an Admin) approves or rejects submitted evidence (module rules 2 and 3).
    Approval emits `milestone.approved`, which MILE-F05 turns into the release."""
    if decision not in c.DECISIONS:
        raise _invalid("decision", "Use approve or reject.")
    with transaction.atomic():
        contract, milestone = _lock(milestone_id)
        now = timezone.now()
        _check_can_decide(contract, milestone, actor_user, as_admin=as_admin, now=now)
        value = _clean_reason(reason, required=as_admin or decision == c.REJECT)
        before = milestone.status
        milestone.status = c.APPROVED if decision == c.APPROVE else c.REJECTED
        milestone.decided_by = actor_user
        milestone.decided_at = now
        milestone.decision_reason = value
        milestone.save(update_fields=["status", "decided_by", "decided_at", "decision_reason", "updated_at"])
        action = f"milestone.{milestone.status}"
        data: dict[str, Any] = {"milestone_id": str(milestone.pk), "as_admin": as_admin}
        if as_admin:
            data["reason"] = value
        audit.record(
            actor=actor_user,
            action=action,
            target_type="milestone",
            target_id=milestone.pk,
            data=data,
            before={"status": before},
            after={"status": milestone.status},
            # `before`/`after` make the audit row keep its own `reason` key, so it is passed here (MILE-T19).
            reason=value if as_admin else None,
        )
        base = {"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq}
        path = f"/contracts/{contract.pk}?tab=milestones"
        if milestone.status == c.APPROVED:
            events.emit(
                "milestone.approved",
                {
                    **base,
                    "amount_minor": milestone.unreleased_minor,
                    "actor_kind": "admin" if as_admin else "user",
                    "actor_id": str(actor_user.pk),
                },
                dedupe_key=f"milestone.approved:{milestone.pk}",
            )
            who = "An Admin" if as_admin else "The investor"
            for user_id in (contract.founder_id, contract.investor_id):
                notify(
                    user_id,
                    "milestone.approved",
                    body=f"{who} approved milestone {milestone.seq}, {milestone.title}. The release is on its way.",
                    payload=base,
                    path=path,
                    dedupe_key=f"milestone.approved:{milestone.pk}:{user_id}",
                )
        else:
            events.emit("milestone.rejected", base, dedupe_key=f"milestone.rejected:{milestone.pk}:{now.isoformat()}")
            who = "An Admin" if as_admin else "The investor"
            notify(
                contract.founder_id,
                "milestone.rejected",
                body=f"{who} rejected the evidence for milestone {milestone.seq}, {milestone.title}: {value} "
                "You can submit new evidence.",
                payload={**base, "reason": value},
                path=path,
                dedupe_key=f"milestone.rejected:{milestone.pk}:{now.isoformat()}",
            )
    logger.info(action, extra={"milestone_id": str(milestone.pk), "as_admin": as_admin})
    return milestone


def escalate_due(now: datetime | None = None) -> int:
    """Submitted milestones whose review window has passed go to an Admin (module rule 3). Returns how many moved."""
    now = now or timezone.now()
    ids = list(
        Milestone.objects.filter(
            status=c.SUBMITTED, review_deadline_at__lte=now, contract__status=cc.ACTIVE
        ).values_list("pk", flat=True)
    )
    moved = 0
    for pk in ids:
        with transaction.atomic():
            milestone = (
                Milestone.objects.select_for_update(no_key=True, skip_locked=True, of=("self",))
                .select_related("contract")
                .filter(pk=pk, status=c.SUBMITTED, review_deadline_at__lte=now, contract__status=cc.ACTIVE)
                .first()
            )
            if milestone is None:
                continue
            _escalate(milestone, now)
            moved += 1
    if moved:
        logger.info("milestones.escalated", extra={"count": moved})
    return moved


def _escalate(milestone: Milestone, now: datetime) -> None:
    contract = milestone.contract
    milestone.status = c.ESCALATED
    milestone.escalated_at = now
    milestone.save(update_fields=["status", "escalated_at", "updated_at"])
    audit.record(
        actor=None,
        action="milestone.escalated",
        target_type="milestone",
        target_id=milestone.pk,
        data={"milestone_id": str(milestone.pk)},
        before={"status": c.SUBMITTED},
        after={"status": c.ESCALATED},
    )
    base = {"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq}
    stamp = milestone.submitted_at.isoformat() if milestone.submitted_at else now.isoformat()
    events.emit("milestone.escalated", base, dedupe_key=f"milestone.escalated:{milestone.pk}:{stamp}")
    alerts.notify_admins(
        "milestone.escalated",
        body=f"The investor did not review milestone {milestone.seq} in time. Please approve or reject it.",
        payload=base,
        area=c.ESCALATION_AREA,
        path="/admin/milestones/escalated",
        dedupe_key=f"milestone.escalated:{milestone.pk}:{stamp}",
    )
    for user_id in (contract.founder_id, contract.investor_id):
        notify(
            user_id,
            "milestone.escalated",
            body=f"Milestone {milestone.seq}, {milestone.title}, was not reviewed within the review window. An Admin "
            "will now approve or reject it.",
            payload=base,
            path=f"/contracts/{contract.pk}?tab=milestones",
            dedupe_key=f"milestone.escalated:{milestone.pk}:{stamp}:{user_id}",
        )
