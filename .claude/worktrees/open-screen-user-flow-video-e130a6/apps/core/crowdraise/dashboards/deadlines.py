"""Current milestone and next deadline of a contract (DASH-F01 rule 6; reused by the investor dashboard)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from crowdraise.dashboards.constants import OPEN_MILESTONE_STATUSES, UNPAID_PHASE_STATUSES


def current_milestone(milestones: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    open_ones = [m for m in milestones if m["status"] in OPEN_MILESTONE_STATUSES]
    return min(open_ones, key=lambda m: m["seq"]) if open_ones else None


def next_deadline(
    contract_status: str,
    phases: Sequence[dict[str, Any]],
    milestones: Sequence[dict[str, Any]],
    now: datetime,
) -> dict[str, Any] | None:
    candidates: list[dict[str, Any]] = []
    if contract_status in ("AWAITING_FUNDING", "PARTIALLY_FUNDED"):
        for phase in phases:
            if phase["status"] in UNPAID_PHASE_STATUSES and phase["due_at"] is not None:
                candidates.append(
                    {"kind": "phase", "ref_id": phase["id"], "seq": phase["seq"], "due_at": phase["due_at"]}
                )
    if contract_status in ("ACTIVE", "DISPUTED"):
        current = current_milestone(milestones)
        if current is not None and current["due_at"] is not None:
            candidates.append(
                {"kind": "milestone", "ref_id": current["id"], "seq": current["seq"], "due_at": current["due_at"]}
            )
    if not candidates:
        return None
    best = min(candidates, key=lambda c: c["due_at"])
    return {**best, "overdue": best["due_at"] < now}
