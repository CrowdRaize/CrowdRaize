"""Automatic agent trigger (NEGO-F08): a message from one party prompts the other party's agent, debounced 10 s."""

import redis
import structlog
from django.conf import settings

from crowdraise.deals import agent
from crowdraise.deals.models import AgentRun, Deal, Party, SenderKind
from crowdraise.deals.services import other_party
from crowdraise.platform import rt

logger = structlog.get_logger(__name__)
DEBOUNCE_SECONDS = 10


def _key(deal_id: str, party: str) -> str:
    return f"deals:agentdebounce:{deal_id}:{party}"


def on_message(deal_id: str, sender_kind: str, seq: int) -> None:
    """Handler body for the `deal.message` event: schedule the other party's run (latest message wins)."""
    from crowdraise.deals.tasks import auto_agent

    if not settings.NEGO_AGENT_AUTO_ENABLED or sender_kind not in (SenderKind.FOUNDER, SenderKind.INVESTOR):
        return
    party = other_party(sender_kind)
    try:
        rt._redis().set(_key(deal_id, party), seq, ex=60)
    except (redis.RedisError, OSError):
        logger.warning("deals.agent_debounce_unavailable")
        return
    auto_agent.apply_async(args=(deal_id, party, seq), countdown=DEBOUNCE_SECONDS)


def run_auto(deal_id: str, party: str, seq: int) -> None:
    try:
        current = rt._redis().get(_key(deal_id, party))
    except (redis.RedisError, OSError):
        return
    if current is None or int(current) != seq:
        return  # a newer message rescheduled it
    deal = Deal.objects.select_related("startup", "founder", "investor").filter(pk=deal_id).first()
    if deal is None:
        return
    user = deal.founder if party == Party.FOUNDER else deal.investor
    agent.request_run(user, deal, party, focus=None, trigger=AgentRun.Trigger.AUTO)
