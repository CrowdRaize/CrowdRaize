"""Dispute subjects `milestone` and `release` (MILE-F10, module rule 7, FR14.1.7).

CNTR owns the one raise path (`disputes.raise_`): it calls `resolve` to find the subject and the money concerned,
moves the contract to DISPUTED and then calls `freeze`. A DISPUTED contract cannot authorize normal releases, so the
milestone's rest is frozen by CNTR alone; a release dispute also holds that release's payout until the dispute is
closed or an outcome lets the payout go (payout blocker `release_dispute_open`).
"""

from datetime import timedelta
from typing import Any
from uuid import UUID

from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts.models import Contract
from crowdraise.disputes.models import CLOSED, Dispute
from crowdraise.disputes.registry import SubjectContext
from crowdraise.milestones import constants as c
from crowdraise.milestones.models import Milestone, OutcomeApplication, Payout, Release

WINDOW = timedelta(days=c.DISPUTE_WINDOW_DAYS)
PAYOUT_LET_GO = (c.OUTCOME_FULL_RELEASE, c.OUTCOME_CONTINUE)


def _other_party(contract: Contract, user: User) -> UUID | None:
    if user.pk == contract.founder_id:
        return contract.investor_id
    if user.pk == contract.investor_id:
        return contract.founder_id
    return None


def milestone_window(milestone: Milestone, now: Any = None) -> tuple[bool, Any]:
    """Open while the milestone is escalated, or for 14 days after its decision (module rule 7)."""
    now = now or timezone.now()
    if milestone.status == c.ESCALATED:
        return True, None
    if milestone.decided_at is None or milestone.status not in c.DISPUTABLE_DECIDED:
        return False, None
    ends = milestone.decided_at + WINDOW
    return now <= ends, ends


def resolve_milestone(subject_id: UUID, user: User) -> SubjectContext | None:
    milestone = Milestone.objects.select_related("contract").filter(pk=subject_id).first()
    if milestone is None:
        return None
    other = _other_party(milestone.contract, user)
    if other is None:
        return None
    window_open, ends = milestone_window(milestone)
    return SubjectContext(
        contract=milestone.contract,
        purchase_id=None,
        other_party_id=other,
        frozen_amount_minor=max(0, milestone.unreleased_minor),
        currency=milestone.currency,
        window_open=window_open,
        window_ends_at=ends,
        freezes_contract=True,
    )


def freeze_milestone(dispute: Dispute) -> None:
    """CNTR's DISPUTED status already stops normal releases of the contract; MILE only records the dispute."""
    audit.record(
        actor=dispute.raised_by,
        action="milestone.disputed",
        target_type="milestone",
        target_id=dispute.subject_id,
        data={"dispute_id": str(dispute.pk), "frozen_amount_minor": dispute.frozen_amount_minor},
    )


def _payout_out(release: Release) -> bool:
    payout = Payout.objects.filter(release=release).first()
    return payout is not None and payout.status in (c.PAYOUT_SENT, c.PAYOUT_PAID)


def resolve_release(subject_id: UUID, user: User) -> SubjectContext | None:
    release = (
        Release.objects.select_related("contract")
        .filter(pk=subject_id, dispute_id__isnull=True)
        .exclude(status__in=(c.RELEASE_PENDING, c.RELEASE_REVERSED))
        .first()
    )
    if release is None:
        return None
    other = _other_party(release.contract, user)
    if other is None:
        return None
    ends = release.created_at + WINDOW
    return SubjectContext(
        contract=release.contract,
        purchase_id=None,
        other_party_id=other,
        frozen_amount_minor=0 if _payout_out(release) else release.net_minor,
        currency=release.currency,
        window_open=timezone.now() <= ends,
        window_ends_at=ends,
        freezes_contract=True,
    )


def freeze_release(dispute: Dispute) -> None:
    """Hold the release's payout while it is not sent yet (the blocker keeps it held on every later try)."""
    Payout.objects.filter(release_id=dispute.subject_id, status__in=(c.PAYOUT_PENDING, c.PAYOUT_FAILED)).update(
        waiting_reason=c.WAIT_RELEASE_DISPUTE_OPEN, updated_at=timezone.now()
    )
    audit.record(
        actor=dispute.raised_by,
        action="release.disputed",
        target_type="release",
        target_id=dispute.subject_id,
        data={"dispute_id": str(dispute.pk), "frozen_amount_minor": dispute.frozen_amount_minor},
    )


def release_dispute_blocker(founder: User, release: Release | None) -> str | None:
    """Payout blocker: an open `release` dispute on this release whose outcome has not let the payout go."""
    if release is None:
        return None
    open_ids = list(
        Dispute.objects.filter(subject_type=c.SUBJECT_RELEASE, subject_id=release.pk)
        .exclude(status__in=CLOSED)
        .values_list("pk", flat=True)
    )
    if not open_ids:
        return None
    let_go = set(
        OutcomeApplication.objects.filter(dispute_id__in=open_ids, outcome__in=PAYOUT_LET_GO).values_list(
            "dispute_id", flat=True
        )
    )
    return c.WAIT_RELEASE_DISPUTE_OPEN if any(pk not in let_go for pk in open_ids) else None
