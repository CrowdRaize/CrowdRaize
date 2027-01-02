"""Who may use a purchase (MKT-F04). Downloads, runs and refunds all start here."""

from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from crowdraise.accounts.models import User
from crowdraise.marketplace.models import Purchase, PurchaseStatus
from crowdraise.platform.errors import DomainError

USABLE = (PurchaseStatus.PAID, PurchaseStatus.DELIVERED)


def not_found() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def purchases_of(user: User) -> QuerySet[Purchase]:
    return Purchase.objects.filter(buyer=user).select_related("listing__published_version", "listing_version", "review")


def find(user: User, purchase_id: Any) -> Purchase | None:
    """The buyer's own purchase in any status."""
    try:
        return purchases_of(user).filter(pk=UUID(str(purchase_id))).first()
    except ValueError:
        return None


def require(user: User, purchase_id: Any, *, lock: bool = False) -> Purchase:
    """The buyer's own purchase while it gives access; anything else is 404. `lock` needs a transaction."""
    try:
        pk = UUID(str(purchase_id))
    except ValueError:
        raise not_found() from None
    rows = purchases_of(user).filter(pk=pk, status__in=USABLE, access_revoked_at__isnull=True)
    if lock:
        rows = rows.select_for_update(of=("self",))
    purchase = rows.first()
    if purchase is None:
        raise not_found()
    return purchase
