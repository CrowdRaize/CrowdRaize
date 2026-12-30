"""Creating and cancelling a contract's funding phases (FUND-F04)."""

import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from crowdraise import contracts, events
from crowdraise.audit import services as audit
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import alerts, fees
from crowdraise.funding import constants as c
from crowdraise.funding.models import FundingPhase

logger = logging.getLogger(__name__)

MISMATCH_REASON = "funding_terms_mismatch"


class InvalidPhases(ValueError):
    """The signed funding terms cannot be turned into phases."""


def _entered_awaiting_funding_at(contract: Contract) -> datetime:
    row = (
        ContractTransition.objects.filter(contract=contract, to_status=cc.AWAITING_FUNDING)
        .order_by("-status_version")
        .values_list("created_at", flat=True)
        .first()
    )
    return row or timezone.now()


def _end_of_day(value: Any) -> datetime:
    day = value if isinstance(value, date) else date.fromisoformat(str(value))
    return datetime.combine(day, time(23, 59, 59), tzinfo=UTC)


def plan(contract: Contract, now: datetime) -> list[dict[str, Any]]:
    """The phase rows for `contract` (not saved). Raises `InvalidPhases` when the terms do not add up."""
    terms = contract.terms_snapshot or {}
    total = terms.get("investment_amount")
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        raise InvalidPhases("investment_amount missing or not a positive integer")
    raw = terms.get("funding_phases") or []
    rows: list[dict[str, Any]]
    if contract.funding_mode == cc.LUMP_SUM or len(raw) <= 1:
        if contract.funding_mode == cc.PHASED and len(raw) == 1 and raw[0].get("amount") != total:
            raise InvalidPhases("single phase amount differs from investment_amount")
        due = _entered_awaiting_funding_at(contract) + timedelta(days=c.LUMP_SUM_DUE_DAYS)
        rows = [{"seq": 1, "amount_minor": total, "due_at": due, "opens_at": now}]
    else:
        rows = []
        try:
            ordered = sorted(raw, key=lambda p: int(p["seq"]))
            for index, item in enumerate(ordered, start=1):
                amount, due = item["amount"], _end_of_day(item["due_date"])
                if int(item["seq"]) != index:
                    raise InvalidPhases("phase numbers are not 1..n")
                if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                    raise InvalidPhases(f"phase {index} amount is not a positive integer")
                opens = now if index == 1 else max(now, due - timedelta(days=c.PHASE_OPENS_DAYS_BEFORE_DUE))
                rows.append({"seq": index, "amount_minor": amount, "due_at": due, "opens_at": opens})
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, InvalidPhases):
                raise
            raise InvalidPhases(f"phase list is malformed: {exc}") from None
        if sum(r["amount_minor"] for r in rows) != total:
            raise InvalidPhases("phase amounts do not add up to investment_amount")
    previous = now
    for row in rows:
        if row["due_at"] <= previous:
            raise InvalidPhases(f"phase {row['seq']} is due in the past or not after the previous phase")
        previous = row["due_at"]
    return rows


def create_phases(contract_id: UUID) -> int:
    """Create the contract's phases once (idempotent). Returns the number created (0 when they existed or the terms
    were invalid). Invalid terms put the contract on a `funding` hold and alert admins; no rows are written."""
    with transaction.atomic():
        contract = Contract.objects.select_for_update(no_key=True).get(pk=contract_id)
        if FundingPhase.objects.filter(contract=contract).exists():
            return 0
        if contract.status not in c.FUNDING_STATES:
            return 0
        now = timezone.now()
        try:
            rows = plan(contract, now)
        except InvalidPhases as exc:
            _flag_invalid(contract, str(exc))
            return 0
        FundingPhase.objects.bulk_create(
            [
                FundingPhase(
                    contract=contract,
                    currency=contract.currency,
                    investor_fee_minor=fees.investor_fee(row["amount_minor"], contract),
                    status=c.SCHEDULED,
                    **row,
                )
                for row in rows
            ]
        )
        audit.record(
            actor=None,
            action="funding.phases_created",
            target_type="contract",
            target_id=contract.pk,
            data={"count": len(rows)},
        )
        events.emit(
            "funding.phases_created",
            {"contract_id": str(contract.pk)},
            dedupe_key=f"funding.phases_created:{contract.pk}",
        )
    logger.info("funding.phases_created", extra={"contract_id": str(contract_id), "count": len(rows)})
    return len(rows)


def _flag_invalid(contract: Contract, problem: str) -> None:
    contracts.set_hold(contract, source=c.HOLD_SOURCE, reason=MISMATCH_REASON, actor=Actor.system("funding"))
    audit.record(
        actor=None,
        action="funding.phases_invalid",
        target_type="contract",
        target_id=contract.pk,
        data={"problem": problem},
    )
    alerts.notify_admins(
        "contract.held",
        body="A signed contract's funding phases do not match its investment amount. It is on hold until reviewed.",
        payload={"contract_id": str(contract.pk), "reason": MISMATCH_REASON},
        path=f"/admin/contracts/{contract.pk}",
        dedupe_key=f"funding.phases_invalid:{contract.pk}",
    )
    logger.warning("funding.phases_invalid", extra={"contract_id": str(contract.pk), "problem": problem})


def cancel_unpaid(contract_id: UUID) -> int:
    """A TERMINATED contract cancels its unpaid phases (paid ones are left for refunds). Returns the count."""
    with transaction.atomic():
        ids = list(
            FundingPhase.objects.select_for_update(no_key=True)
            .filter(contract_id=contract_id, status__in=c.CANCELLABLE)
            .values_list("pk", flat=True)
        )
        if ids:
            FundingPhase.objects.filter(pk__in=ids).update(status=c.CANCELLED, updated_at=timezone.now())
            audit.record(
                actor=None,
                action="funding.phases_cancelled",
                target_type="contract",
                target_id=contract_id,
                data={"count": len(ids)},
            )
    return len(ids)
