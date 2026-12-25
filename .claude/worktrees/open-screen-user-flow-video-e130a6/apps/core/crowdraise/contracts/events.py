"""Event handlers of the contracts app."""

import logging
from uuid import UUID

from crowdraise import events
from crowdraise.contracts import services
from crowdraise.deals.models import Deal
from crowdraise.events.models import OutboxEvent
from crowdraise.platform.errors import DomainError

logger = logging.getLogger(__name__)


@events.subscribe("deal.agreed")
def on_deal_agreed(event: OutboxEvent) -> None:
    """Create the DRAFT contract. Idempotent: an existing contract is fine; other failures retry via the outbox."""
    deal = Deal.objects.filter(pk=UUID(event.payload["deal_id"])).first()
    if deal is None:
        return
    try:
        contract = services.create_from_deal(deal, actor=None)
    except DomainError as exc:
        if exc.code in ("contract_exists", "deal_not_agreed") and deal.contract_id is not None:
            logger.info("contracts.contract_exists", extra={"deal_id": str(deal.pk)})
            return
        if exc.code == "contract_exists":
            logger.info("contracts.contract_exists", extra={"deal_id": str(deal.pk)})
            return
        logger.error("contracts.create_failed", extra={"deal_id": str(deal.pk), "code": exc.code})
        raise
    try:
        from crowdraise.legal import drafts as legal_drafts

        legal_drafts.create_draft(contract.founder, contract.pk)
    except Exception as exc:
        logger.warning(
            "contracts.auto_draft_skipped", extra={"contract_id": str(contract.pk), "error": type(exc).__name__}
        )


@events.subscribe("contract.state_changed")
def close_pending_termination(event: OutboxEvent) -> None:
    from crowdraise.contracts import constants as c
    from crowdraise.contracts.termination import cancel_pending

    data = event.payload
    if (
        data.get("from") == c.ACTIVE
        and data.get("to") not in (None, c.ACTIVE)
        and data.get("event") != "terminated_mutual"
    ):
        cancel_pending(UUID(data["contract_id"]), changed_at=event.created_at)


@events.subscribe("deal.abandoned")
def cancel_abandoned_draft(event: OutboxEvent) -> None:
    from django.db import transaction

    from crowdraise.contracts import constants as c
    from crowdraise.contracts.models import Contract
    from crowdraise.contracts.termination import cancel
    from crowdraise.contracts.transitions import Actor

    with transaction.atomic():
        contract = (
            Contract.objects.select_for_update()
            .filter(deal_id=event.payload["deal_id"])
            .exclude(status__in=c.TERMINAL)
            .first()
        )
        if contract is None:
            return
        if contract.status != c.DRAFT:
            logger.warning(
                "contract.abandon_ignored", extra={"contract_id": str(contract.pk), "deal_id": str(contract.deal_id)}
            )
            return
        cancel(contract.pk, actor=Actor.system("deal_abandoned"), reason="deal_abandoned")
