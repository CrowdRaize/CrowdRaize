from django.contrib import admin

from crowdraise.milestones.models import (
    Milestone,
    MilestoneExtension,
    OutcomeApplication,
    Payout,
    PayoutAccount,
    PayoutAccountChange,
    Release,
    StatementSnapshot,
)


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin[Milestone]):
    """Read-only: milestones change only through MILE's services."""

    list_display = ("contract", "seq", "title", "status", "release_amount_minor", "released_amount_minor", "due_at")
    list_filter = ("status",)
    exclude = ("evidence",)

    def has_add_permission(self, request: object) -> bool:
        return False

    def has_change_permission(self, request: object, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        return False


@admin.register(PayoutAccount)
class PayoutAccountAdmin(admin.ModelAdmin[PayoutAccount]):
    """Read-only: payout accounts change only through `milestones.payouts` (no bank data beyond the last four)."""

    list_display = ("user", "provider", "provider_account_id", "status", "bank_last4", "onboarded_at", "last_synced_at")
    list_filter = ("status", "provider")
    exclude = ("external_account_ref",)

    def has_add_permission(self, request: object) -> bool:
        return False

    def has_change_permission(self, request: object, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        return False


class _ReadOnly(admin.ModelAdmin):  # type: ignore[type-arg]
    def has_add_permission(self, request: object) -> bool:
        return False

    def has_change_permission(self, request: object, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        return False


@admin.register(Release)
class ReleaseAdmin(_ReadOnly):
    """Read-only: releases change only through `milestones.releases` (MILE-F05)."""

    list_display = ("milestone", "status", "gross_minor", "fee_minor", "net_minor", "waiting_reason", "created_at")
    list_filter = ("status",)


@admin.register(Payout)
class PayoutAdmin(_ReadOnly):
    """Read-only: payouts change only through `milestones.payouts` (MILE-F05)."""

    list_display = ("recipient", "status", "amount_minor", "waiting_reason", "attempts", "sent_at", "paid_at")
    list_filter = ("status",)


@admin.register(StatementSnapshot)
class StatementSnapshotAdmin(_ReadOnly):
    """Read-only: the final statement is frozen at completion (MILE-F07)."""

    list_display = ("contract", "generated_at")


@admin.register(MilestoneExtension)
class MilestoneExtensionAdmin(_ReadOnly):
    list_display = ("milestone", "old_due_at", "new_due_at", "dispute_id", "created_at")


@admin.register(OutcomeApplication)
class OutcomeApplicationAdmin(_ReadOnly):
    list_display = ("dispute_id", "outcome", "milestone", "release", "created_at")
    list_filter = ("outcome",)


@admin.register(PayoutAccountChange)
class PayoutAccountChangeAdmin(_ReadOnly):
    list_display = ("user", "payout_account", "source", "changed_at", "release_hold_until", "released_notified_at")
    list_filter = ("source",)
