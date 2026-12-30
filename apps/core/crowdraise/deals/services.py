import uuid
from typing import Any
from uuid import UUID

import structlog
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, F, IntegerField, OuterRef, Q, QuerySet, Subquery, Value, When
from django.db.models.functions import Coalesce

from crowdraise import events
from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.deals import registry, status
from crowdraise.deals.models import Deal, DealMessage, DealStatus, Party
from crowdraise.notifications.services import notify
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups
from crowdraise.startups.models import StartupStatus

logger = structlog.get_logger(__name__)


# --- participants ---------------------------------------------------------------------------------------------------


def party_of(user: Any, deal: Deal) -> str | None:
    if user.pk == deal.founder_id:
        return Party.FOUNDER
    if user.pk == deal.investor_id:
        return Party.INVESTOR
    return None


def other_party(party: str) -> str:
    return Party.INVESTOR if party == Party.FOUNDER else Party.FOUNDER


def for_participant(user: Any, deal_id: Any) -> Deal:
    """The deal, if `user` is its founder or investor; otherwise `404 not_found` (also for unknown ids)."""
    try:
        key = uuid.UUID(str(deal_id))
    except ValueError:
        key = None
    deal = (
        Deal.objects.select_related("startup", "founder", "investor").filter(pk=key).first()
        if key is not None
        else None
    )
    if deal is None or party_of(user, deal) is None:
        raise DomainError("not_found", "Not found.", 404)
    return deal


def with_message_fields(queryset: QuerySet[Deal], user: User) -> QuerySet[Deal]:
    """Annotate `last_message` and `unread_count` inputs in the same query (no N+1)."""
    last = DealMessage.objects.filter(deal=OuterRef("pk"), seq=OuterRef("last_message_seq"))
    unread = (
        DealMessage.objects.filter(deal=OuterRef("pk"), seq__gt=OuterRef("my_read_seq"))
        .exclude(sender_id=user.pk)
        .order_by()
        .values("deal")
        .annotate(c=Count("pk"))
        .values("c")
    )
    return queryset.annotate(
        my_read_seq=Case(
            When(founder=user, then=F("founder_last_read_seq")),
            default=F("investor_last_read_seq"),
            output_field=IntegerField(),
        ),
        lm_kind=Subquery(last.values("sender_kind")[:1]),
        lm_body=Subquery(last.values("body")[:1]),
        lm_created_at=Subquery(last.values("created_at")[:1]),
        lm_hidden_at=Subquery(last.values("moderation_hidden_at")[:1]),
        unread=Coalesce(Subquery(unread, output_field=IntegerField()), Value(0)),
    )


def annotated(user: User, deal_id: Any) -> Deal:
    """One deal with the message fields, for responses that render a single deal."""
    return with_message_fields(Deal.objects.select_related("startup", "founder", "investor"), user).get(pk=deal_id)


def list_for_user(user: User, *, role: str | None, statuses: list[str] | None) -> QuerySet[Deal]:
    queryset = with_message_fields(
        Deal.objects.filter(Q(founder=user) | Q(investor=user)).select_related("startup", "founder", "investor"), user
    )
    if role == Party.FOUNDER:
        queryset = queryset.filter(founder=user)
    elif role == Party.INVESTOR:
        queryset = queryset.filter(investor=user)
    if statuses:
        queryset = queryset.filter(status__in=statuses)
    return queryset


# --- create ---------------------------------------------------------------------------------------------------------


def create_or_get(investor: User, startup_id: Any) -> tuple[Deal, bool]:
    """Open a deal on a published startup. An existing deal (any status) is returned as is: `(deal, False)`."""
    startup = startups.get_for_viewer(investor, startup_id)
    existing = _existing(investor, startup.pk)
    if existing is not None:
        return existing, False
    if startup.status != StartupStatus.PUBLISHED:
        raise DomainError("startup_not_open", "This startup is not open for new deals.", 409)
    try:
        with transaction.atomic():
            deal = Deal.objects.create(startup=startup, founder=startup.owner, investor=investor)
            audit.record(
                actor=investor,
                action="deal.created",
                target_type="deal",
                target_id=deal.pk,
                data={"startup_id": str(startup.pk)},
            )
            events.emit(
                "deal.created",
                {
                    "deal_id": str(deal.pk),
                    "startup_id": str(startup.pk),
                    "founder_id": str(startup.owner_id),
                    "investor_id": str(investor.pk),
                },
                dedupe_key=f"deal.created:{deal.pk}",
            )
            notify(
                startup.owner_id,
                "deal.created",
                body=f"An investor opened a deal on {startup.name}.",
                payload={"deal_id": str(deal.pk), "startup_id": str(startup.pk), "startup_name": startup.name},
                path=f"/deals/{deal.pk}",
                dedupe_key=f"deal.created:{deal.pk}",
            )
    except IntegrityError:
        existing = _existing(investor, startup.pk)
        if existing is None:
            raise
        return existing, False
    logger.info("deals.created", deal_id=str(deal.pk))
    return deal, True


def _existing(investor: User, startup_id: UUID) -> Deal | None:
    return (
        Deal.objects.select_related("startup", "founder", "investor")
        .filter(investor=investor, startup_id=startup_id)
        .first()
    )


# --- abandon --------------------------------------------------------------------------------------------------------


def abandon(user: User, deal: Deal, reason: str) -> Deal:
    party = party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if locked.status in (DealStatus.CONTRACTED, DealStatus.ABANDONED):
            raise DomainError(
                "illegal_transition",
                f"A deal cannot move from {locked.status} to {DealStatus.ABANDONED}.",
                409,
                {"from": locked.status, "to": DealStatus.ABANDONED},
            )
        for guard in registry.abandon_guards:
            message = guard(locked)
            if message is not None:
                raise DomainError(
                    "deal_has_active_contract", "This deal cannot be abandoned.", 409, {"message": message}
                )
        status.transition(locked, DealStatus.ABANDONED, actor_party=party, reason=reason)
        audit.record(
            actor=user,
            action="deal.abandoned",
            target_type="deal",
            target_id=deal.pk,
            data={"deal_id": str(deal.pk), "party": party},
        )
        events.emit(
            "deal.abandoned",
            {"deal_id": str(deal.pk), "startup_id": str(deal.startup_id), "abandoned_by": party},
            dedupe_key=f"deal.abandoned:{deal.pk}",
        )
    return annotated(user, deal.pk)


# --- hand-offs used by CNTR and LEGAL -------------------------------------------------------------------------------


def mark_contracting(deal: Deal, *, contract_id: UUID) -> Deal:
    with transaction.atomic():
        status.transition(deal, DealStatus.CONTRACTING)
        deal.contract_id = contract_id
        deal.save(update_fields=["contract_id"])
    return deal


def mark_contracted(deal: Deal) -> Deal:
    return status.transition(deal, DealStatus.CONTRACTED)


def reopen_for_changes(deal: Deal, *, actor: User, reason: str) -> Deal:
    """agreed | contracting -> open; clears `contract_id` and runs the `on_reopen` hooks (F12 hooks in)."""
    if deal.status not in (DealStatus.AGREED, DealStatus.CONTRACTING):
        raise DomainError(
            "illegal_transition",
            f"A deal cannot move from {deal.status} to {DealStatus.OPEN}.",
            409,
            {"from": deal.status, "to": DealStatus.OPEN},
        )
    with transaction.atomic():
        status.transition(deal, DealStatus.OPEN)
        deal.contract_id = None
        deal.save(update_fields=["contract_id"])
        for hook in registry.on_reopen:
            hook(deal, actor=actor, reason=reason)
        audit.record(
            actor=actor, action="deal.reopened", target_type="deal", target_id=deal.pk, data={"deal_id": str(deal.pk)}
        )
    return deal


def confirmed_summary(deal: Deal) -> Any:
    """The latest confirmed Deal Summary, or `None` (NEGO-F12)."""
    from crowdraise.deals import summary

    return summary.confirmed_summary(deal)


def engagement_states(investor: User, startup_ids: list[UUID]) -> dict[UUID, str]:
    """MATCH engagement provider: `contracted` and `abandoned` deals, everything else `none`."""
    states = dict.fromkeys(startup_ids, "none")
    for startup_id, deal_status in Deal.objects.filter(investor=investor, startup_id__in=startup_ids).values_list(
        "startup_id", "status"
    ):
        if deal_status in (DealStatus.CONTRACTED, DealStatus.ABANDONED):
            states[startup_id] = str(deal_status)
    return states


def has_deal(user: Any, startup: Any) -> bool:
    """ADVS access rule: an investor with a deal (any status) may use `investor_dd` sessions for the startup."""
    return getattr(user, "role", None) == Role.INVESTOR and Deal.objects.filter(investor=user, startup=startup).exists()
