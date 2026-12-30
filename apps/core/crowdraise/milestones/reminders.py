"""Milestone due reminders and overdue flags (MILE-F06, spec §8 M7.6, module rule 5).

The hourly sweep reminds the founder 3 days before a milestone is due and tells both parties once when it becomes
overdue. The row's timestamps (`due_reminded_at`, `overdue_flagged_at`) record that a notice went out, and the
notification dedupe keys make a crashed-and-rerun sweep safe. Overdue is information only: it never changes the
contract's status or blocks a release.
"""

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from crowdraise import events
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.milestones import constants as c
from crowdraise.milestones.models import Milestone
from crowdraise.notifications import notify

logger = logging.getLogger(__name__)

DUE_REMINDER_DAYS = 3
REMINDABLE = (c.PENDING, c.REJECTED)  # the founder still has to deliver
REMINDER_STATES = (cc.ACTIVE,)
OVERDUE_STATES = (cc.ACTIVE, cc.DISPUTED)
# Delivered but not decided: still overdue, but the text says a decision is pending.
AWAITING_DECISION = (c.SUBMITTED, c.APPROVED, c.ESCALATED)


@dataclass
class RunStats:
    checked: int = 0
    due_sent: int = 0
    overdue_sent: int = 0
    errors: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def has_overdue_milestone(contract: Contract) -> bool:
    """Any milestone of the contract past its due date and not released or refunded (one indexed EXISTS)."""
    return (
        Milestone.objects.filter(contract_id=contract.pk, due_at__lt=timezone.now())
        .exclude(status__in=c.CLOSED)
        .exists()
    )


def reset_for_new_due(milestone: Milestone) -> list[str]:
    """F10: an extension moves `due_at`; the new date is reminded and flagged once more. Returns the changed fields
    for the caller's `save(update_fields=...)`."""
    milestone.due_reminded_at = None
    milestone.overdue_flagged_at = None
    return ["due_reminded_at", "overdue_flagged_at"]


def candidates(now: datetime) -> list[UUID]:
    """Milestones that could need a reminder or an overdue notice now."""
    due = Q(
        due_reminded_at__isnull=True,
        status__in=REMINDABLE,
        contract__status__in=REMINDER_STATES,
        due_at__gt=now,
        due_at__lte=now + timedelta(days=DUE_REMINDER_DAYS),
    )
    overdue = Q(overdue_flagged_at__isnull=True, contract__status__in=OVERDUE_STATES, due_at__lt=now) & ~Q(
        status__in=c.CLOSED
    )
    return list(Milestone.objects.filter(due | overdue).order_by("due_at", "id").values_list("pk", flat=True))


def process_milestone(milestone_id: UUID, now: datetime, stats: RunStats) -> None:
    with transaction.atomic():
        milestone = (
            Milestone.objects.select_for_update(no_key=True, skip_locked=True, of=("self",))
            .select_related("contract")
            .filter(pk=milestone_id)
            .first()
        )
        if milestone is None:  # gone, or another sweep holds it
            return
        stats.checked += 1
        contract = milestone.contract
        if now > milestone.due_at:
            if (
                milestone.overdue_flagged_at is None
                and contract.status in OVERDUE_STATES
                and milestone.status not in c.CLOSED
            ):
                _flag_overdue(milestone, contract, now)
                stats.overdue_sent += 1
            return
        if (
            milestone.due_reminded_at is None
            and milestone.status in REMINDABLE
            and contract.status in REMINDER_STATES
            and milestone.due_at - timedelta(days=DUE_REMINDER_DAYS) <= now
        ):
            _remind(milestone, contract, now)
            stats.due_sent += 1


def _path(contract: Contract) -> str:
    return f"/contracts/{contract.pk}?tab=milestones"


def _due_text(when: datetime) -> str:
    return when.strftime("%b %d, %Y").replace(" 0", " ")


def _remind(milestone: Milestone, contract: Contract, now: datetime) -> None:
    milestone.due_reminded_at = now
    milestone.save(update_fields=["due_reminded_at", "updated_at"])
    notify(
        contract.founder_id,
        "milestone.due",
        body=f"Milestone {milestone.seq}, {milestone.title}, is due on {_due_text(milestone.due_at)}. Submit your "
        "evidence before then.",
        payload={"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq},
        path=_path(contract),
        dedupe_key=f"milestone.due:{milestone.pk}:{milestone.due_at}",  # an F10 extension reminds once more
    )


def _flag_overdue(milestone: Milestone, contract: Contract, now: datetime) -> None:
    milestone.overdue_flagged_at = now
    milestone.save(update_fields=["overdue_flagged_at", "updated_at"])
    payload = {"contract_id": str(contract.pk), "milestone_id": str(milestone.pk), "seq": milestone.seq}
    audit.record(
        actor=None,
        action="milestone.overdue",
        target_type="milestone",
        target_id=milestone.pk,
        data={**payload, "status": milestone.status, "due_at": milestone.due_at.isoformat()},
    )
    events.emit("milestone.overdue", payload, dedupe_key=f"milestone.overdue:{milestone.pk}:{milestone.due_at}")
    name = f"Milestone {milestone.seq}, {milestone.title}, was due on {_due_text(milestone.due_at)}"
    if milestone.status == c.ESCALATED:
        founder_text = f"{name}. Your evidence was delivered late and an Admin decision is pending."
        investor_text = f"{name}. The evidence arrived late and an Admin is deciding it."
    elif milestone.status in AWAITING_DECISION:
        founder_text = f"{name}. Your evidence was delivered late and the investor's decision is pending."
        investor_text = f"{name}. The evidence arrived late and is waiting for your decision."
    else:
        founder_text = f"{name} and is now overdue. Submit your evidence as soon as you can."
        investor_text = f"{name} and is now overdue. The founder has not submitted evidence yet."
    for user_id, body in ((contract.founder_id, founder_text), (contract.investor_id, investor_text)):
        notify(
            user_id,
            "milestone.overdue",
            body=body,
            payload=payload,
            path=_path(contract),
            dedupe_key=f"milestone.overdue:{milestone.pk}:{milestone.due_at}:{user_id}",
        )


def process(now: datetime | None = None) -> dict[str, Any]:
    """One idempotent run; safe to repeat any number of times."""
    now = now or timezone.now()
    stats = RunStats()
    for milestone_id in candidates(now):
        try:
            process_milestone(milestone_id, now, stats)
        except Exception:
            stats.errors += 1
            logger.exception("milestones.reminder_failed", extra={"milestone_id": str(milestone_id)})
    logger.info("milestones.reminders", extra=stats.as_dict())
    return stats.as_dict()
