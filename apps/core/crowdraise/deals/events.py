"""Event handlers of the deals app."""

from uuid import UUID

from crowdraise import events
from crowdraise.deals import messages
from crowdraise.deals.models import Deal, DealMessage
from crowdraise.events.models import OutboxEvent


@events.subscribe("deal.abandoned")
def post_abandoned_note(event: OutboxEvent) -> None:
    """Tell the room who walked away. Idempotent: one note per deal."""
    deal = Deal.objects.filter(pk=UUID(event.payload["deal_id"])).first()
    if deal is None or DealMessage.objects.filter(deal=deal, meta__kind="deal_abandoned").exists():
        return
    party = event.payload.get("abandoned_by") or "other party"
    messages.post_system_message(deal, f"This deal was abandoned by the {party}.", {"kind": "deal_abandoned"})


@events.subscribe("deal.message")
def trigger_agent(event: OutboxEvent) -> None:
    """A human message prompts the other party's private agent (debounced; NEGO-F08)."""
    from crowdraise.deals import auto

    auto.on_message(event.payload["deal_id"], event.payload["sender_kind"], int(event.payload["seq"]))


@events.subscribe("deal.message")
def trigger_extraction(event: OutboxEvent) -> None:
    """A human message prompts the orchestrator to read the new shared messages (debounced; NEGO-F09)."""
    from crowdraise.deals import extract

    extract.on_message(event.payload["deal_id"], event.payload["sender_kind"])


@events.subscribe("deal.terms_discussed")
def evaluate_deadlocks(event: OutboxEvent) -> None:
    """Fresh mentions may have made a term stuck (NEGO-F10)."""
    from crowdraise.deals.tasks import evaluate_deadlocks as task

    task.delay(event.payload["deal_id"], list(event.payload["term_keys"]))
