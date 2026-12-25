"""Event handlers of the milestones app (discovered by `events` at start-up). Handlers are idempotent."""

from uuid import UUID

from crowdraise import events
from crowdraise.contracts import constants as cc
from crowdraise.events.models import OutboxEvent


@events.subscribe("contract.state_changed")
def create_milestones(event: OutboxEvent) -> None:
    """MILE-F01: entering AWAITING_FUNDING creates the milestone rows from the signed terms (module rule 9)."""
    if event.payload.get("to") != cc.AWAITING_FUNDING:
        return
    from crowdraise.milestones import services

    services.create_for_contract(UUID(str(event.payload["contract_id"])))


@events.subscribe("milestone.approved")
def release_approved_milestone(event: OutboxEvent) -> None:
    """MILE-F05: an approved milestone is released (idempotent: one release per milestone)."""
    from crowdraise.contracts.transitions import Actor
    from crowdraise.milestones import releases
    from crowdraise.milestones.models import Milestone

    milestone = Milestone.objects.filter(pk=UUID(str(event.payload["milestone_id"]))).first()
    if milestone is None:
        return
    actor_id = event.payload.get("actor_id")
    kind = "admin" if event.payload.get("actor_kind") == "admin" else "user"
    actor = Actor(kind, UUID(str(actor_id))) if actor_id else releases.SYSTEM_ACTOR
    releases.request_release(milestone, actor=actor)


@events.subscribe("payout_account.activated")
def resume_on_account_activated(event: OutboxEvent) -> None:
    """MILE-F05: money waiting for an active payout account goes on."""
    from crowdraise.milestones import releases

    releases.resume_founder(UUID(str(event.payload["user_id"])))


@events.subscribe("user.status_changed")
def resume_on_reinstated(event: OutboxEvent) -> None:
    """MILE-F05: a founder back to `active` gets their waiting payouts."""
    from crowdraise.accounts.models import UserStatus
    from crowdraise.milestones import releases

    if event.payload.get("to") == UserStatus.ACTIVE:
        releases.resume_founder(UUID(str(event.payload["user_id"])))


@events.subscribe("release.completed")
def evaluate_completion(event: OutboxEvent) -> None:
    """MILE-F07: every release may be the last one; completion is checked after it (idempotent)."""
    from crowdraise.milestones import completion

    completion.evaluate(UUID(str(event.payload["contract_id"])))


@events.subscribe("payout_account.bank_changed")
def hold_on_bank_change(event: OutboxEvent) -> None:
    """MILE-F11: a new bank account at the provider starts the release hold and tells the investors."""
    from crowdraise.milestones import holds

    payload = event.payload
    holds.record_change(
        UUID(str(payload["user_id"])),
        UUID(str(payload["payout_account_id"])),
        str(payload.get("old_ref") or ""),
        str(payload["new_ref"]),
    )
