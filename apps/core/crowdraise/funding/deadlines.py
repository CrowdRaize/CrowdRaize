"""Phase deadlines (FUND-F08, module rule 9, D-9): payment reminders, overdue marking and the funding default.

One beat run (`funding.process_phase_deadlines`, every 15 minutes; `manage.py process_phase_deadlines --now`) looks at
every open phase of a contract that is still being funded. Each phase is handled in its own transaction with the
contract and phase rows locked (contract first); one failure is logged and skipped.

Clocks pause (nothing is written) while the contract is on hold, while payments are switched off, until
`timer_resume_at` (48 hours after a hold is lifted), and while an ACH debit is in flight (FUND-A8). Nothing here moves
money: the `TERMINATED` contract is refunded by FUND-F09.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from crowdraise import contracts, events
from crowdraise.audit import services as audit
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import constants as c
from crowdraise.funding import gate
from crowdraise.funding.models import FundingPhase
from crowdraise.notifications import notify
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)

SYSTEM_ACTOR = Actor.system("funding")


@dataclass
class RunStats:
    checked: int = 0
    reminders: int = 0
    overdue: int = 0
    defaulted: int = 0
    paused: int = 0
    errors: int = 0
    defaulted_contracts: set[UUID] = field(default_factory=set)

    def as_log(self) -> dict[str, int]:
        return {
            "checked": self.checked,
            "reminders": self.reminders,
            "overdue": self.overdue,
            "defaulted": self.defaulted,
            "paused": self.paused,
            "errors": self.errors,
        }


# --- rules -----------------------------------------------------------------------------------------------------------


def due_day_start(phase: FundingPhase) -> datetime:
    """`D`: 00:00 UTC of the phase's due date."""
    day = phase.due_at.astimezone(UTC).date()
    return datetime.combine(day, time.min, tzinfo=UTC)


def grace_ends_at(phase: FundingPhase) -> datetime:
    return phase.due_at + timedelta(days=settings.FUNDING_GRACE_DAYS)


def default_at(phase: FundingPhase) -> datetime:
    """The contract may default once this has passed (and the phase is overdue and not paused)."""
    return max(grace_ends_at(phase), phase.timer_resume_at or phase.due_at)


def pause_reason(contract: Contract, phase: FundingPhase, now: datetime, switch_on: bool) -> str:
    """Why the clocks of this phase are paused right now, or "" (FUND-A8)."""
    if contract.on_hold:
        return "on_hold"
    if not switch_on:
        return "payments_off"
    if phase.timer_resume_at is not None and phase.timer_resume_at > now:
        return "resuming"
    if (
        phase.payment_started_at is not None
        and phase.status in c.PAYABLE_WITH_REQUEST
        and now - phase.payment_started_at < timedelta(days=settings.ACH_PROCESSING_PAUSE_DAYS)
    ):
        return "ach_processing"
    return ""


def due_reminder(phase: FundingPhase, now: datetime) -> tuple[str, str, list[str]] | None:
    """The latest reminder point reached and not yet sent: `(key, words, keys_to_record)`, or None."""
    start = due_day_start(phase)
    reached = [(key, words) for key, days, words in c.REMINDER_POINTS if now >= start - timedelta(days=days)]
    if not reached:
        return None
    sent = set(phase.reminders_sent or [])
    key, words = reached[-1]
    if key in sent:
        return None
    keys = [k for k, _ in reached]
    return key, words, keys


def _wants_reminder(phase: FundingPhase) -> bool:
    return phase.status in c.REMINDER_STATUSES or (phase.status == c.SCHEDULED and bool(phase.blocked_reason))


# --- one phase -------------------------------------------------------------------------------------------------------


def _payload(contract: Contract, phase: FundingPhase) -> dict[str, Any]:
    return {"contract_id": str(contract.pk), "phase_id": str(phase.pk), "seq": phase.seq}


def _remind(contract: Contract, phase: FundingPhase, now: datetime) -> bool:
    found = due_reminder(phase, now)
    if found is None:
        return False
    key, words, keys = found
    amount = money.format(phase.amount_due_minor, phase.currency)
    date = phase.due_at.astimezone(UTC).date().isoformat()
    notify(
        contract.investor_id,
        "phase.due_reminder",
        body=f"Phase {phase.seq} payment of {amount} is due on {date} ({words}).",
        payload={**_payload(contract, phase), "due_at": phase.due_at.isoformat().replace("+00:00", "Z")},
        path=f"/contracts/{contract.pk}#payments",
        dedupe_key=f"phase.due_reminder:{phase.pk}:{key}",
    )
    phase.reminders_sent = sorted(set(phase.reminders_sent or []) | set(keys), key=_point_order)
    phase.save(update_fields=["reminders_sent", "updated_at"])
    return True


def _point_order(key: str) -> int:
    return [k for k, _, _ in c.REMINDER_POINTS].index(key) if key in {k for k, _, _ in c.REMINDER_POINTS} else 99


def _mark_overdue(contract: Contract, phase: FundingPhase) -> None:
    before = phase.status
    phase.status = c.OVERDUE
    phase.save(update_fields=["status", "updated_at"])
    audit.record(
        actor=None,
        action="funding.phase_overdue",
        target_type="funding_phase",
        target_id=phase.pk,
        data={"seq": phase.seq, "from": before, "due_at": phase.due_at.isoformat()},
    )
    payload = _payload(contract, phase)
    key = f"phase.overdue:{phase.pk}"
    events.emit("phase.overdue", payload, dedupe_key=key)
    grace_date = grace_ends_at(phase).astimezone(UTC).date().isoformat()
    path = f"/contracts/{contract.pk}#payments"
    notify(
        contract.investor_id,
        "phase.overdue",
        body=(
            f"Phase {phase.seq} payment is overdue. If it is not paid by {grace_date}, the contract will end and any "
            "money already held will be refunded."
        ),
        payload=payload,
        path=path,
        dedupe_key=key,
    )
    notify(
        contract.founder_id,
        "phase.overdue",
        body=f"The investor's payment for phase {phase.seq} is overdue.",
        payload=payload,
        path=path,
        dedupe_key=key,
    )


def _default(contract: Contract, phase: FundingPhase) -> bool:
    try:
        with transaction.atomic():
            contracts.transition(
                contract.pk,
                "funding_defaulted",
                actor=SYSTEM_ACTOR,
                payload={
                    # CNTR-F02's schema: `phase_seq` and `refund="remaining"` (FUND-F09 refunds what was paid).
                    "phase_seq": phase.seq,
                    "refund": "remaining",
                    "phase_id": str(phase.pk),
                    "seq": phase.seq,
                    "reason": c.DEFAULT_REASON,
                },
            )
    except DomainError as exc:
        level = logging.INFO if exc.code == "illegal_transition" else logging.WARNING
        logger.log(level, "funding.default_skipped", extra={"contract_id": str(contract.pk), "code": exc.code})
        return False
    audit.record(
        actor=None,
        action="funding.default",
        target_type="contract",
        target_id=contract.pk,
        data={"phase_id": str(phase.pk), "seq": phase.seq, "due_at": phase.due_at.isoformat()},
    )
    return True


def process_phase(phase_id: UUID, now: datetime, switch_on: bool, stats: RunStats) -> None:
    with transaction.atomic():
        contract_id = FundingPhase.objects.filter(pk=phase_id).values_list("contract_id", flat=True).first()
        if contract_id is None:
            return
        contract = Contract.objects.select_for_update(no_key=True).get(pk=contract_id)
        phase = FundingPhase.objects.select_for_update(no_key=True).get(pk=phase_id)
        if contract.status not in c.FUNDING_STATES or phase.status not in c.DEADLINE_STATUSES:
            return
        if phase.status == c.SCHEDULED and phase.opens_at > now:
            return
        stats.checked += 1
        if pause_reason(contract, phase, now, switch_on):
            stats.paused += 1
            return
        if now <= phase.due_at:
            if _wants_reminder(phase) and _remind(contract, phase, now):
                stats.reminders += 1
            return
        if phase.status != c.OVERDUE:
            _mark_overdue(contract, phase)
            stats.overdue += 1
        if now > default_at(phase) and contract.pk not in stats.defaulted_contracts:
            stats.defaulted_contracts.add(contract.pk)  # one transition per contract per run
            if _default(contract, phase):
                stats.defaulted += 1


# --- the run ---------------------------------------------------------------------------------------------------------


def candidates(now: datetime) -> list[UUID]:
    """Open phases of contracts being funded that could need something now (due within the reminder lookahead)."""
    return list(
        FundingPhase.objects.filter(
            contract__status__in=c.FUNDING_STATES,
            due_at__lt=now + timedelta(days=c.REMINDER_LOOKAHEAD_DAYS),
        )
        .filter(Q(status=c.SCHEDULED, opens_at__lte=now) | Q(status__in=c.DEADLINE_STATUSES[1:]))
        .order_by("contract_id", "seq")
        .values_list("pk", flat=True)
    )


def process(now: datetime | None = None) -> RunStats:
    """One idempotent run; safe to repeat any number of times."""
    now = now or timezone.now()
    stats = RunStats()
    switch_on = gate.enabled()
    for phase_id in candidates(now):
        try:
            process_phase(phase_id, now, switch_on, stats)
        except Exception:
            stats.errors += 1
            logger.exception("funding.deadline_failed", extra={"phase_id": str(phase_id)})
    logger.info("funding.deadlines", extra=stats.as_log())
    return stats


def resume_after_hold(contract_id: UUID, now: datetime | None = None) -> int:
    """`contract.cleared`: give every open phase `FUNDING_TIMER_RESUME_HOURS` before anything can happen. Idempotent
    (the later of the stored and the new resume time is kept)."""
    resume = (now or timezone.now()) + timedelta(hours=settings.FUNDING_TIMER_RESUME_HOURS)
    with transaction.atomic():
        phases = list(
            FundingPhase.objects.select_for_update(no_key=True).filter(
                contract_id=contract_id, status__in=c.DEADLINE_STATUSES
            )
        )
        changed = 0
        for phase in phases:
            if phase.timer_resume_at is None or phase.timer_resume_at < resume:
                phase.timer_resume_at = resume
                phase.save(update_fields=["timer_resume_at", "updated_at"])
                changed += 1
    return changed
