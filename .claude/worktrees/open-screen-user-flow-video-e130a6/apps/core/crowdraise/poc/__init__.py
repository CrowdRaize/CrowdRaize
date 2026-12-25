"""CrowdRaise PoC Runtime & Studio domain app (crowdraise.poc)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from crowdraise.poc.reporting import register_system_reporter

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from crowdraise.accounts.models import User
    from crowdraise.poc.models import PocSite, PocUpgrade


def takedown(poc: PocSite, actor: User | None, reason: str) -> None:
    """Admin/system takedown interface for ADMN-F04/F12."""
    from crowdraise.poc import publishing

    publishing.takedown(poc, actor, reason)


def clear_takedown(poc: PocSite, actor: User | None, reason: str) -> None:
    """Admin/system clear-takedown interface for ADMN-F04/F12."""
    from crowdraise.poc import publishing

    publishing.clear_takedown(poc, actor, reason)


def register_credit_spender(fn: object, refund: object | None = None) -> None:
    """Register the prepaid credit spender for PoC quotas (MKT-F06 slot)."""
    from crowdraise.poc import quotas

    quotas.register_credit_spender(fn, refund=refund)  # type: ignore[arg-type]


def list_upgrade_requests(status: str = "requested") -> QuerySet[PocUpgrade]:
    """List PoC upgrade requests oldest first (ADMN-F12 interface)."""
    from crowdraise.poc import upgrades

    return upgrades.list_upgrade_requests(status=status)


def decide_upgrade(upgrade: PocUpgrade, decision: str, actor: User, reason: str) -> PocUpgrade:
    """Approve or reject a PoC upgrade request (ADMN-F12 interface)."""
    from crowdraise.poc import upgrades

    return upgrades.decide_upgrade(upgrade, decision, actor, reason)


__all__ = [
    "clear_takedown",
    "decide_upgrade",
    "list_upgrade_requests",
    "register_credit_spender",
    "register_system_reporter",
    "takedown",
]
