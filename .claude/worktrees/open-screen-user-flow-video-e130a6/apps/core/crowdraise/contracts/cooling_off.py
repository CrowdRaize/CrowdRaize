"""The cooling-off timer (CNTR-F04): enter hooks for COOLING_OFF and ACTIVE, and the beat sweep."""

import logging
from datetime import timedelta
from typing import Any

from django.utils import timezone

from crowdraise import events
from crowdraise.contracts import constants as c
from crowdraise.contracts import transitions
from crowdraise.contracts.models import Contract
from crowdraise.notifications import notify
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)
BATCH = 200
SKIPPED_CODES = {"illegal_transition", "contract_on_hold", "cooling_off_not_elapsed", "dispute_open"}


def _both(contract: Contract, event_type: str, body: str, key: str) -> None:
    for party_id in (contract.founder_id, contract.investor_id):
        notify(
            party_id,
            event_type,
            body=body,
            payload={"contract_id": str(contract.pk)},
            path=f"/contracts/{contract.pk}",
            dedupe_key=key,
        )


def on_enter_cooling_off(ctx: transitions.GuardContext) -> None:
    """First entry sets the clock; a return from a dispute leaves it alone (the timer is wall-clock, CNTR-A8)."""
    contract = ctx.contract
    if contract.cooling_off_started_at is not None:
        return
    contract.cooling_off_started_at = ctx.now
    contract.cooling_off_ends_at = ctx.now + timedelta(days=contract.cooling_off_days)
    contract.save(update_fields=["cooling_off_started_at", "cooling_off_ends_at"])
    key = f"cooling_off.started:{contract.pk}"
    events.emit(
        "cooling_off.started",
        {"contract_id": str(contract.pk), "ends_at": contract.cooling_off_ends_at.strftime("%Y-%m-%dT%H:%M:%SZ")},
        dedupe_key=key,
    )
    ends = contract.cooling_off_ends_at
    _both(
        contract,
        "cooling_off.started",
        f"Cooling-off period started. It ends on {ends.strftime('%B')} {ends.day}, {ends.year}. "
        "Your payment stays held and nothing is released during this time.",
        key,
    )


def on_enter_active(ctx: transitions.GuardContext) -> None:
    if ctx.event != "cooling_off_elapsed":
        return
    contract = ctx.contract
    key = f"cooling_off.ended:{contract.pk}"
    events.emit(
        "cooling_off.ended",
        {"contract_id": str(contract.pk), "ended_at": ctx.now.strftime("%Y-%m-%dT%H:%M:%SZ")},
        dedupe_key=key,
    )
    _both(
        contract,
        "cooling_off.ended",
        "Cooling-off ended. The contract is now active and milestones are unlocked.",
        key,
    )


def register() -> None:
    transitions.register_enter_hook(c.COOLING_OFF, on_enter_cooling_off)
    transitions.register_enter_hook(c.ACTIVE, on_enter_active)


def fire_elapsed(now: Any = None) -> dict[str, int]:
    """Advance every due contract, each in its own transaction. Returns `{"due", "advanced"}`."""
    from crowdraise.contracts import services

    now = now or timezone.now()
    ids = list(
        Contract.objects.filter(status=c.COOLING_OFF, on_hold=False, cooling_off_ends_at__lte=now)
        .order_by("cooling_off_ends_at")
        .values_list("pk", flat=True)[:BATCH]
    )
    advanced = 0
    for contract_id in ids:
        try:
            services.transition(contract_id, "cooling_off_elapsed", actor=transitions.Actor.system("cooling_off_timer"))
            advanced += 1
        except DomainError as exc:
            if exc.code in SKIPPED_CODES:
                logger.info("contracts.cooling_off_skipped", extra={"contract_id": str(contract_id), "code": exc.code})
            else:
                logger.error("contracts.cooling_off_failed", extra={"contract_id": str(contract_id), "code": exc.code})
        except Exception:
            logger.exception("contracts.cooling_off_failed", extra={"contract_id": str(contract_id)})
    result = {"due": len(ids), "advanced": advanced}
    logger.info("contracts.cooling_off_sweep", extra=result)
    return result
