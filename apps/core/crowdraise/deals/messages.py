"""Shared chat messages (NEGO-F02): gap-free `seq` per deal, send, history, moderation and system messages."""

import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import redis
import structlog
from django.db import transaction
from rest_framework.exceptions import Throttled

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.deals import ratelimit, services
from crowdraise.deals.models import Deal, DealMessage, DealStatus, SenderKind
from crowdraise.notifications.services import notify
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

HIDDEN_NOTE = "removed by CrowdRaise"
MAX_HISTORY = 200
NOTIFY_WINDOW_SECONDS = 600
PREVIEW_CHARS = 120


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def render(message: DealMessage) -> dict[str, Any]:
    """The one message shape used by REST and WebSocket. Hidden messages lose their body (module rule 13)."""
    data: dict[str, Any] = {
        "id": str(message.pk),
        "deal_id": str(message.deal_id),
        "seq": message.seq,
        "sender_kind": message.sender_kind,
        "sender_id": str(message.sender_id) if message.sender_id else None,
        "body": message.body,
        "client_id": str(message.client_id) if message.client_id else None,
        "meta": message.meta,
        "hidden": message.hidden,
        "created_at": iso(message.created_at),
    }
    if message.hidden:
        data["body"] = None
        data["hidden_reason"] = HIDDEN_NOTE
    return data


# --- append ---------------------------------------------------------------------------------------------------------


def _append(
    deal_id: Any,
    *,
    sender: User | None,
    sender_kind: str,
    body: str,
    client_id: uuid.UUID | None = None,
    meta: dict[str, Any] | None = None,
) -> tuple[DealMessage, bool]:
    with transaction.atomic():
        deal = Deal.objects.select_for_update(no_key=True).select_related("startup").get(pk=deal_id)
        if client_id is not None and sender is not None:
            existing = DealMessage.objects.filter(deal=deal, sender=sender, client_id=client_id).first()
            if existing is not None:
                return existing, False
        deal.last_message_seq += 1
        deal.save(update_fields=["last_message_seq", "updated_at"])
        message = DealMessage.objects.create(
            deal=deal,
            sender=sender,
            sender_kind=sender_kind,
            body=body,
            seq=deal.last_message_seq,
            client_id=client_id,
            meta=meta or {},
        )
        audit.record(
            actor=sender,
            action="deal.message_sent",
            target_type="deal",
            target_id=deal.pk,
            data={"deal_id": str(deal.pk), "seq": message.seq, "sender_kind": sender_kind},
        )
        events.emit(
            "deal.message",
            {"deal_id": str(deal.pk), "seq": message.seq, "sender_kind": sender_kind},
            dedupe_key=f"deal.message:{deal.pk}:{message.seq}",
        )
        rt.publish(f"room:{deal.pk}", "message.new", {"message": render(message)})
        if sender is not None:
            _notify_if_offline(deal, sender, message.seq)
    return message, True


def append(
    deal_id: Any,
    *,
    sender: User | None,
    sender_kind: str,
    body: str,
    client_id: uuid.UUID | None = None,
    meta: dict[str, Any] | None = None,
) -> DealMessage:
    """Add a message with the next `seq` (the deal row is locked, so `seq` is gap-free and race-safe)."""
    return _append(deal_id, sender=sender, sender_kind=sender_kind, body=body, client_id=client_id, meta=meta)[0]


def post_system_message(deal: Deal, body: str, meta: dict[str, Any], *, kind: str = SenderKind.SYSTEM) -> DealMessage:
    """A message from the platform (`system`) or the orchestrator. Not rate limited, no offline notification."""
    if kind not in (SenderKind.SYSTEM, SenderKind.ORCHESTRATOR):
        raise ValueError("kind must be 'system' or 'orchestrator'")
    return append(deal.pk, sender=None, sender_kind=kind, body=body, meta=meta)


def _is_online(deal_id: Any, user_id: Any) -> bool:
    try:
        return bool(rt._redis().exists(f"rt:presence:room:{deal_id}:{user_id}"))
    except (redis.RedisError, OSError):
        return False


def _notify_if_offline(deal: Deal, sender: User, seq: int) -> None:
    recipient_id = deal.investor_id if sender.pk == deal.founder_id else deal.founder_id
    if _is_online(deal.pk, recipient_id):
        return
    window = int(time.time() // NOTIFY_WINDOW_SECONDS)
    notify(
        recipient_id,
        "deal.message",
        body=f"New message about {deal.startup.name}.",
        payload={"deal_id": str(deal.pk), "seq": seq, "startup_name": deal.startup.name},
        path=f"/deals/{deal.pk}",
        dedupe_key=f"deal.message:{deal.pk}:{recipient_id}:{window}",
    )


# --- send (REST and WebSocket) ----------------------------------------------------------------------------------------


def send(user: User, deal: Deal, body: str, client_id: uuid.UUID) -> tuple[DealMessage, bool]:
    """A participant's message. Returns `(message, created)`; a repeated `client_id` returns the first message."""
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    if deal.status == DealStatus.ABANDONED:
        raise DomainError("deal_read_only", "This deal was abandoned and is read-only.", 409)
    existing = DealMessage.objects.filter(deal=deal, sender=user, client_id=client_id).first()
    if existing is not None:
        return existing, False
    wait = ratelimit.check_message_rate(user.pk)
    if wait:
        raise Throttled(wait=wait)
    return _append(deal.pk, sender=user, sender_kind=party, body=body, client_id=client_id)


# --- history --------------------------------------------------------------------------------------------------------


def history(deal: Deal, *, after_seq: int | None, before_seq: int | None, limit: int = MAX_HISTORY) -> dict[str, Any]:
    queryset = DealMessage.objects.filter(deal=deal)
    if after_seq is not None:
        rows = list(queryset.filter(seq__gt=after_seq).order_by("seq")[:limit])
    elif before_seq is not None:
        rows = list(queryset.filter(seq__lt=before_seq).order_by("-seq")[:limit])[::-1]
    else:
        rows = list(queryset.order_by("-seq")[:limit])[::-1]
    first_seq = rows[0].seq if rows else (before_seq if before_seq is not None else 0)
    more = queryset.filter(seq__lt=first_seq).exists() if first_seq else False
    return {"results": [render(m) for m in rows], "latest_seq": deal.last_message_seq, "has_more_before": more}


# --- moderation hooks (ADMN) ------------------------------------------------------------------------------------------


def _check_reason(reason: str) -> str:
    if not reason or len(reason) > 50:
        raise ValueError("reason must be a short code of 1 to 50 characters")
    return reason


def hide_message(message: DealMessage, actor: User, reason: str) -> DealMessage:
    """Hide a message from both parties (body replaced by a note). Idempotent."""
    from django.utils import timezone

    _check_reason(reason)
    with transaction.atomic():
        locked = DealMessage.objects.select_for_update().get(pk=message.pk)
        if not locked.hidden:
            locked.moderation_hidden_at = timezone.now()
            locked.moderation_reason = reason
            locked.save(update_fields=["moderation_hidden_at", "moderation_reason", "updated_at"])
            audit.record(
                actor=actor,
                action="deal.message_hidden",
                target_type="deal",
                target_id=locked.deal_id,
                data={"deal_id": str(locked.deal_id), "seq": locked.seq, "reason_code": reason},
            )
            rt.publish(f"room:{locked.deal_id}", "message.hidden", {"seq": locked.seq})
    message.moderation_hidden_at, message.moderation_reason = locked.moderation_hidden_at, locked.moderation_reason
    return message


def restore_message(message: DealMessage, actor: User, reason: str) -> DealMessage:
    _check_reason(reason)
    with transaction.atomic():
        locked = DealMessage.objects.select_for_update().get(pk=message.pk)
        if locked.hidden:
            locked.moderation_hidden_at = None
            locked.moderation_reason = None
            locked.save(update_fields=["moderation_hidden_at", "moderation_reason", "updated_at"])
            audit.record(
                actor=actor,
                action="deal.message_restored",
                target_type="deal",
                target_id=locked.deal_id,
                data={"deal_id": str(locked.deal_id), "seq": locked.seq, "reason_code": reason},
            )
            rt.publish(f"room:{locked.deal_id}", "message.restored", {"message": render(locked)})
    message.moderation_hidden_at, message.moderation_reason = None, None
    return message


def message_for_report(user: User, message_id: Any) -> DealMessage:
    """A shared message the user may report: they must be a participant of its deal."""
    try:
        key = uuid.UUID(str(message_id))
    except ValueError:
        key = None
    message = DealMessage.objects.select_related("deal").filter(pk=key).first() if key else None
    if message is None or services.party_of(user, message.deal) is None:
        raise DomainError("not_found", "Not found.", 404)
    return message


# --- real-time room authorizer ----------------------------------------------------------------------------------------


def authorize_room(user_id: uuid.UUID, channel: str) -> bool:
    """Who may subscribe to `room:{deal}` (both parties) and `room:{deal}:party:{role}` (that party only)."""
    try:
        match = re.fullmatch(r"room:([0-9a-f-]{36})(?::party:(founder|investor))?", channel)
        if match is None:
            return False
        row = Deal.objects.filter(pk=uuid.UUID(match.group(1))).values_list("founder_id", "investor_id").first()
        if row is None:
            return False
        founder_id, investor_id = row
        party = match.group(2)
        if party is None:
            return user_id in (founder_id, investor_id)
        return user_id == (founder_id if party == "founder" else investor_id)
    except Exception:
        logger.exception("deals.authorize_room_failed")
        return False
