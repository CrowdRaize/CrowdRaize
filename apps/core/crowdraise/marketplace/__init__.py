"""The agent marketplace (MKT). Other modules use these functions; imports are lazy, so this file is import-safe.

marketplace.refund_purchase(purchase, cause="admin", actor=admin, reason="...", enforce_policy=False)
marketplace.decide_purchase_dispute(dispute, outcome="refund", actor=admin, reason="...")   # MKT-F13, for ADMN
marketplace.hide_review(review, actor=admin, reason="...")
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.disputes.models import Dispute
    from crowdraise.marketplace.models import MarketplaceRefund, Purchase, PurchaseDecision, Review

__all__ = ["decide_purchase_dispute", "hide_review", "refund_purchase", "restore_review", "review_for_report"]


def refund_purchase(
    purchase: "Purchase", *, cause: str, actor: "User | None", reason: str, enforce_policy: bool = True
) -> "MarketplaceRefund":
    from crowdraise.marketplace import refunds

    return refunds.refund_purchase(purchase, cause=cause, actor=actor, reason=reason, enforce_policy=enforce_policy)


def decide_purchase_dispute(dispute: "Dispute", *, outcome: str, actor: "User", reason: str) -> "PurchaseDecision":
    from crowdraise.marketplace import decisions

    return decisions.decide(dispute, outcome=outcome, actor=actor, reason=reason)


def hide_review(review: "Review", *, actor: "User", reason: str) -> "Review":
    from crowdraise.marketplace import reviews

    return reviews.hide(review, actor=actor, reason=reason)


def restore_review(review: "Review", *, actor: "User", reason: str) -> "Review":
    from crowdraise.marketplace import reviews

    return reviews.restore(review, actor=actor, reason=reason)


def review_for_report(user: "User", review_id: Any) -> "Review":
    from crowdraise.marketplace import reviews

    return reviews.for_report(user, review_id)
