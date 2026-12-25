"""Milestones, releases and founder payouts (MILE). Import-safe before the app registry is ready.

MILE-F01: milestone rows are created from the signed contract's `terms_snapshot` when it enters AWAITING_FUNDING
(`services.create_for_contract`) and listed at `GET /api/v1/contracts/{id}/milestones`.
"""

from typing import Any


def apply_outcome(milestone: Any, outcome: str, amounts: Any, dispute: Any, actor: Any = None) -> Any:
    """MILE-F10: carry out the decision on a `milestone` or `release` dispute (see `milestones.outcomes`)."""
    from .outcomes import apply_outcome as apply

    return apply(milestone, outcome, amounts, dispute, actor)
