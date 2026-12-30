"""Real-time room behaviour (NEGO-F03): typing, read receipts and the connect-time sync, shared by WS and REST."""

from typing import Any

import redis
import structlog
from django.db import transaction
from rest_framework.exceptions import ValidationError

from crowdraise.accounts.models import User, UserStatus
from crowdraise.deals import services
from crowdraise.deals.models import Deal, DealStatus
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

TYPING_TTL_SECONDS = 3


def participant(user_id: Any, deal_id: Any) -> tuple[User, Deal, str]:
    """The user, the deal and the user's party. `404 not_found` for non-participants, `403` for inactive accounts."""
    user = User.objects.filter(pk=user_id).first() if user_id else None
    if user is None:
        raise DomainError("not_found", "Not found.", 404)
    deal = services.for_participant(user, deal_id)
    if user.status != UserStatus.ACTIVE:
        raise DomainError("account_not_active", "Your account is not active.", 403, {"status": user.status})
    return user, deal, str(services.party_of(user, deal))


def typing(user: User, deal: Deal, party: str) -> None:
    """Tell the room this party is typing: at most one event per 3 s per user; never stored."""
    if deal.status == DealStatus.ABANDONED:
        return
    try:
        fresh = rt._redis().set(f"deals:typing:{deal.pk}:{user.pk}", 1, nx=True, ex=TYPING_TTL_SECONDS)
    except (redis.RedisError, OSError):
        logger.warning("deals.typing_unavailable")
        return
    if fresh:
        rt.publish(f"room:{deal.pk}", "typing", {"party": party})


def mark_read(deal: Deal, party: str, seq: int) -> int:
    """Move the party's read pointer forward (never back); publishes `read` when it moved. Returns the pointer."""
    column = f"{party}_last_read_seq"
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if not 0 <= seq <= locked.last_message_seq:
            raise ValidationError({"seq": [f"Must be between 0 and {locked.last_message_seq}."]})
        current = getattr(locked, column)
        if seq > current:
            setattr(locked, column, seq)
            locked.save(update_fields=[column, "updated_at"])
            rt.publish(f"room:{deal.pk}", "read", {"party": party, "seq": seq})
            current = seq
    setattr(deal, column, current)
    return int(current)


def sync_state(deal: Deal, party: str) -> dict[str, int]:
    return {"latest_seq": deal.last_message_seq, "last_read_seq": getattr(deal, f"{party}_last_read_seq")}
