"""Every cross-module read of the dashboards. Modules that are not built yet (ledger, funding phases, milestones,
releases, distributions) read as empty, so dashboards work today and fill in as those apps arrive. Functions take
ids and return plain data; no per-row queries."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from django.apps import apps
from django.db.models import Q

from crowdraise.accounts.models import User
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.deals.models import Deal
from crowdraise.startups.models import Startup


def _model(app_label: str, name: str) -> Any:
    try:
        return apps.get_model(app_label, name)
    except LookupError:
        return None


def short_name(user: User) -> str:
    parts = user.full_name.split()
    if not parts:
        return "Someone"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0].upper()}."


def contracts_of(user: User, role: str) -> list[Contract]:
    column = "founder" if role == "founder" else "investor"
    return list(
        Contract.objects.filter(**{column: user})
        .select_related("startup", "founder", "investor")
        .order_by("-updated_at")
    )


def founder_startups(user: User) -> list[Startup]:
    return list(Startup.objects.filter(owner=user).order_by("-created_at", "-id"))


def deals_of(user: User, role: str) -> list[Deal]:
    column = "founder" if role == "founder" else "investor"
    return list(
        Deal.objects.filter(**{column: user}).select_related("startup", "founder", "investor").order_by("-updated_at")
    )


def phases_for(contract_ids: Sequence[UUID]) -> list[dict[str, Any]]:
    model = _model("funding", "FundingPhase")
    if model is None or not contract_ids:
        return []
    return list(
        model.objects.filter(contract_id__in=contract_ids).values(
            "id", "contract_id", "seq", "amount_minor", "status", "due_at", "paid_at"
        )
    )


def milestones_for(contract_ids: Sequence[UUID]) -> list[dict[str, Any]]:
    model = _model("milestones", "Milestone")
    if model is None or not contract_ids:
        return []
    return list(
        model.objects.filter(contract_id__in=contract_ids).values(
            "id",
            "contract_id",
            "seq",
            "title",
            "release_amount_minor",
            "released_amount_minor",
            "due_at",
            "status",
            "decided_at",
            "updated_at",
        )
    )


def transitions_since(contract_ids: Sequence[UUID], limit: int) -> list[dict[str, Any]]:
    if not contract_ids:
        return []
    rows = (
        ContractTransition.objects.filter(contract_id__in=contract_ids)
        .exclude(from_status__isnull=True)
        .order_by("-created_at")
        .values("contract_id", "to_status", "event", "status_version", "created_at")[:limit]
    )
    return [dict(row) for row in rows]


def releases_for(contract_ids: Sequence[UUID], limit: int) -> list[dict[str, Any]]:
    model = _model("milestones", "Release")
    if model is None or not contract_ids:
        return []
    return list(
        model.objects.filter(milestone__contract_id__in=contract_ids)
        .order_by("-created_at")
        .values(
            "id", "milestone_id", "milestone__contract_id", "milestone__seq", "gross_minor", "fee_minor", "created_at"
        )[:limit]
    )


def allocations_sent(
    *, contract_ids: Sequence[UUID] = (), investor: User | None = None, limit: int
) -> list[dict[str, Any]]:
    model = _model("distributions", "DistributionAllocation")
    if model is None:
        return []
    query = Q(status="sent")
    if investor is not None:
        query &= Q(investor=investor)
    else:
        query &= Q(contract_id__in=contract_ids)
    return list(
        model.objects.filter(query)
        .order_by("-created_at")
        .values(
            "id",
            "distribution_id",
            "contract_id",
            "investor_id",
            "amount_minor",
            "created_at",
            "updated_at",
            "distribution__currency",
            "distribution__completed_at",
        )[:limit]
    )


def deal_ids_created(user: User, role: str, limit: int) -> list[Deal]:
    column = "founder" if role == "founder" else "investor"
    return list(
        Deal.objects.filter(**{column: user})
        .select_related("startup", "investor", "founder")
        .order_by("-created_at")[:limit]
    )


def ledger_sums(
    contract_ids: Sequence[UUID], account_kind: str, *, by_day: bool = False, since: datetime | None = None
) -> list[tuple[UUID, str, Any, int, str]]:
    """`ledger.sum_postings_grouped` once FUND-F01 exists; empty before that."""
    try:
        from crowdraise import ledger
    except ImportError:
        return []
    return list(ledger.sum_postings_grouped(contract_ids, account_kind=account_kind, by_day=by_day, since=since))


def awaiting_review_count(user: User) -> int:
    """Deals in `summary_pending` whose current draft summary the investor has not confirmed yet."""
    from crowdraise.deals.models import DealSummary

    return DealSummary.objects.filter(
        deal__investor=user,
        deal__status="summary_pending",
        status=DealSummary.Status.DRAFT,
        investor_confirmed_at__isnull=True,
    ).count()


def has_contract_with_startup(user: User, startup_id: UUID) -> bool:
    return (
        Contract.objects.filter(investor=user, startup_id=startup_id)
        .exclude(status__in=("COMPLETED", "TERMINATED"))
        .exists()
    )


def has_deal_with_startup(user: User, startup_id: UUID) -> bool:
    return Deal.objects.filter(
        investor=user, startup_id=startup_id, status__in=("open", "summary_pending", "agreed")
    ).exists()


def startup_owner_id(startup_id: UUID) -> UUID | None:
    return Startup.objects.filter(pk=startup_id).values_list("owner_id", flat=True).first()


def contract_parties(contract_id: UUID) -> set[UUID]:
    row = Contract.objects.filter(pk=contract_id).values_list("founder_id", "investor_id").first()
    return set(row) if row else set()


def deal_parties(deal_id: UUID) -> set[UUID]:
    row = Deal.objects.filter(pk=deal_id).values_list("founder_id", "investor_id").first()
    return set(row) if row else set()


def _contract_id_of(app_label: str, model: str, lookup: str, object_id: UUID) -> UUID | None:
    cls = _model(app_label, model)
    if cls is None:
        return None
    value = cls.objects.filter(pk=object_id).values_list(lookup, flat=True).first()
    return value  # type: ignore[no-any-return]


def contract_of_related(kind: str, object_id: UUID) -> UUID | None:
    """The contract owning a milestone, release, phase or refund; None when that module does not exist yet."""
    where = {
        "milestone_id": ("milestones", "Milestone", "contract_id"),
        "release_id": ("milestones", "Release", "milestone__contract_id"),
        "phase_id": ("funding", "FundingPhase", "contract_id"),
        "refund_id": ("funding", "Refund", "contract_id"),
    }[kind]
    return _contract_id_of(*where, object_id)


def distribution_recipients(distribution_id: UUID) -> set[UUID]:
    dist = _model("distributions", "Distribution")
    alloc = _model("distributions", "DistributionAllocation")
    if dist is None or alloc is None:
        return set()
    owner = dist.objects.filter(pk=distribution_id).values_list("startup__owner_id", flat=True).first()
    investors = set(alloc.objects.filter(distribution_id=distribution_id).values_list("investor_id", flat=True))
    return ({owner} if owner else set()) | investors


def watchers_of_startup(startup_id: UUID) -> set[UUID]:
    """Owner plus investors who may see progress (live contract or open deal)."""
    people: set[UUID] = set()
    owner = startup_owner_id(startup_id)
    if owner:
        people.add(owner)
    people |= set(
        Contract.objects.filter(startup_id=startup_id)
        .exclude(status__in=("COMPLETED", "TERMINATED"))
        .values_list("investor_id", flat=True)
    )
    people |= set(
        Deal.objects.filter(startup_id=startup_id, status__in=("open", "summary_pending", "agreed")).values_list(
            "investor_id", flat=True
        )
    )
    return people


def active_dashboard_users(ids: set[UUID]) -> set[UUID]:
    return set(
        User.objects.filter(pk__in=ids, status="active", role__in=("founder", "investor")).values_list("pk", flat=True)
    )
