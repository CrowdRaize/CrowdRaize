"""Contract completion (MILE-F07, spec §8 M7.8, §9, MILE-A16).

MILE checks why a contract is or is not complete (useful for support and tests); the transition and its guard stay in
CNTR (`completed`, guard `term_not_ended`). A contract completes when it is ACTIVE, not on hold, has no open
dispute, every milestone is `released` or `refunded`, the term has ended and its held payment is exactly 0. A
non-zero held balance alerts admins and never transitions. Completion freezes a `StatementSnapshot` (F08 fills it).
FUND closes the held payment when it sees COMPLETED (FUND-F09).
"""

import logging
from collections import Counter
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from crowdraise import contracts, disputes
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import alerts
from crowdraise.funding import held as held_mod
from crowdraise.milestones import constants as c
from crowdraise.milestones import statements
from crowdraise.milestones.models import Milestone, StatementSnapshot
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)

ACTOR = Actor.system("milestones")


def _milestone_closed(status: str) -> bool:
    # A `partially_released` milestone counts only when its rest was refunded; F10 records that part. Until then it
    # never counts.
    return status in c.CLOSED


def evaluate(contract_id: UUID, *, now: datetime | None = None) -> str:
    """Complete the contract when everything is done; otherwise return why not. Idempotent."""
    now = now or timezone.now()
    with transaction.atomic():
        contract = Contract.objects.select_for_update(no_key=True).filter(pk=contract_id).first()
        if contract is None or contract.status != cc.ACTIVE:
            return c.NOT_ACTIVE
        if contract.on_hold:
            return c.ON_HOLD
        if disputes.has_open_contract_dispute(contract.pk):
            return c.DISPUTE_OPEN
        statuses = list(Milestone.objects.filter(contract=contract).values_list("status", flat=True))
        if not statuses:
            return c.NO_MILESTONES
        if not all(_milestone_closed(s) for s in statuses):
            return c.MILESTONES_OPEN
        if contract.term_end_date is None or now.date() < contract.term_end_date:
            return c.TERM_NOT_ENDED
        balance = held_mod.balance(contract)
        if balance != 0:
            _alert_balance(contract, balance)
            return c.HELD_BALANCE_NONZERO
        try:
            contracts.transition(contract.pk, "completed", actor=ACTOR, payload={"all_milestones_released": True})
        except DomainError as exc:
            if exc.code == c.TERM_NOT_ENDED:  # CNTR's guard stays the authority
                return c.TERM_NOT_ENDED
            raise
        snapshot, _ = StatementSnapshot.objects.get_or_create(
            contract=contract, defaults={"data": statements.build(contract), "generated_at": now}
        )
        audit.record(
            actor=None,
            action="contract.completed_by_milestones",
            target_type="contract",
            target_id=contract.pk,
            data={"milestones": len(statuses), "statement_snapshot_id": str(snapshot.pk)},
        )
    logger.info("milestones.contract_completed", extra={"contract_id": str(contract_id)})
    return c.COMPLETED


def _alert_balance(contract: Contract, balance: int) -> None:
    alerts.notify_admins(
        "transfer.failed",
        body=f"A contract has every milestone done but its held payment still has {balance} minor units, so it "
        "was not completed. Please reconcile it.",
        payload={"contract_id": str(contract.pk), "kind": "completion_balance", "held_balance_minor": balance},
        area=c.COMPLETION_ALERT_AREA,
        path=f"/admin/contracts/{contract.pk}",
        dedupe_key=f"completion_balance:{contract.pk}:{balance}",
    )
    logger.error(
        "milestones.completion_balance_nonzero",
        extra={"contract_id": str(contract.pk), "held_balance_minor": balance},
    )


def candidates() -> list[UUID]:
    """ACTIVE contracts that have milestones and none still open (one query; only these get locked)."""
    open_statuses = [s for s in c.STATUSES if s not in c.CLOSED]
    return list(
        Contract.objects.filter(status=cc.ACTIVE, milestones__isnull=False)
        .exclude(milestones__status__in=open_statuses)
        .distinct()
        .values_list("pk", flat=True)
    )


def evaluate_all(now: datetime | None = None) -> dict[str, Any]:
    """The daily sweep: evaluate every candidate; counts per result (plus `errors`)."""
    counts: Counter[str] = Counter()
    for contract_id in candidates():
        try:
            counts[evaluate(contract_id, now=now)] += 1
        except Exception:
            counts["errors"] += 1
            logger.exception("milestones.completion_failed", extra={"contract_id": str(contract_id)})
    result = dict(counts)
    logger.info("milestones.completions", extra=result)
    return result
