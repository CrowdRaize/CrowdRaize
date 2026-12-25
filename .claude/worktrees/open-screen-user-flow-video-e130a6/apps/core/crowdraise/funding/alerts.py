"""Admin alerts for funding problems (FUND-A6), used by F04, F05, F07, F08 and F09."""

from typing import Any
from uuid import UUID

from django.db.models import Q

from crowdraise.accounts.models import UserStatus
from crowdraise.auth.models import AdminProfile
from crowdraise.notifications import notify


def admin_ids(area: str = "monitoring") -> list[UUID]:
    """Active admins holding `area`, plus every active Super Admin."""
    return list(
        AdminProfile.objects.filter(deactivated_at__isnull=True, user__status=UserStatus.ACTIVE)
        .filter(Q(is_super_admin=True) | Q(permissions__contains=[area]))
        .values_list("user_id", flat=True)
    )


def notify_admins(
    event_type: str, *, body: str, payload: dict[str, Any], area: str = "monitoring", dedupe_key: str, path: str = ""
) -> int:
    """Send one notification per admin (catalogue type `event_type`). Must run in a transaction. Returns the count."""
    ids = admin_ids(area)
    for admin_id in ids:
        notify(admin_id, event_type, body=body, payload=payload, path=path, dedupe_key=f"{dedupe_key}:{admin_id}")
    return len(ids)
