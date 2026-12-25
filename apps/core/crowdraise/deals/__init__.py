"""Deals (NEGO): one negotiation room per (startup, investor). Import-safe before the app registry is ready.

deals.for_participant(user, deal_id) -> Deal      # 404 for non-participants
deals.party_of(user, deal) -> "founder" | "investor" | None
deals.mark_contracting(deal, contract_id=...) / mark_contracted(deal) / reopen_for_changes(deal, actor=, reason=)
deals.register_abandon_guard(fn)                  # fn(deal) -> str | None
deals.on_reopen.append(fn)                        # fn(deal, *, actor, reason)
"""

from typing import TYPE_CHECKING, Any
from uuid import UUID

from crowdraise.deals.registry import on_reopen, register_abandon_guard

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.deals.models import Deal, DealMessage

__all__ = [
    "confirmed_summary",
    "for_participant",
    "hide_message",
    "message_for_report",
    "post_system_message",
    "restore_message",
    "mark_contracted",
    "mark_contracting",
    "on_reopen",
    "other_party",
    "party_of",
    "register_abandon_guard",
    "reopen_for_changes",
    "summary_for",
]


def for_participant(user: "User", deal_id: Any) -> "Deal":
    from crowdraise.deals import services

    return services.for_participant(user, deal_id)


def party_of(user: "User", deal: "Deal") -> str | None:
    from crowdraise.deals import services

    return services.party_of(user, deal)


def other_party(party: str) -> str:
    from crowdraise.deals import services

    return services.other_party(party)


def mark_contracting(deal: "Deal", *, contract_id: UUID) -> "Deal":
    from crowdraise.deals import services

    return services.mark_contracting(deal, contract_id=contract_id)


def mark_contracted(deal: "Deal") -> "Deal":
    from crowdraise.deals import services

    return services.mark_contracted(deal)


def reopen_for_changes(deal: "Deal", *, actor: "User", reason: str) -> "Deal":
    from crowdraise.deals import services

    return services.reopen_for_changes(deal, actor=actor, reason=reason)


def confirmed_summary(deal: "Deal") -> Any:
    from crowdraise.deals import services

    return services.confirmed_summary(deal)


def summary_for(deal: "Deal", version: int | None = None) -> Any:
    from crowdraise.deals import summary

    return summary.summary_for(deal, version)


def hide_message(message: "DealMessage", actor: "User", reason: str) -> "DealMessage":
    from crowdraise.deals import messages

    return messages.hide_message(message, actor, reason)


def restore_message(message: "DealMessage", actor: "User", reason: str) -> "DealMessage":
    from crowdraise.deals import messages

    return messages.restore_message(message, actor, reason)


def message_for_report(user: "User", message_id: Any) -> "DealMessage":
    from crowdraise.deals import messages

    return messages.message_for_report(user, message_id)


def post_system_message(deal: "Deal", body: str, meta: dict[str, Any], *, kind: str = "system") -> "DealMessage":
    from crowdraise.deals import messages

    return messages.post_system_message(deal, body, meta, kind=kind)
