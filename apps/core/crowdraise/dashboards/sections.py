"""Which dashboard sections a domain event invalidates (DASH-F06; mirrors the table in the architecture file)."""

SECTIONS = ("metrics", "startups", "contracts", "milestones", "funding", "activity", "investments", "progress")

_CONTRACT = ("metrics", "startups", "contracts", "milestones", "investments", "activity")
_PAYMENT = ("metrics", "startups", "contracts", "funding", "investments", "activity")
_MILESTONE = ("milestones", "contracts", "investments", "activity")
_DEAL = ("metrics", "startups", "activity")

EVENT_SECTIONS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("contract.created", "contract.state_changed"), _CONTRACT),
    **dict.fromkeys(
        (
            "phase.paid",
            "payment.succeeded",
            "payment.failed",
            "payment.returned",
            "payment.late_received",
            "refund.completed",
        ),
        _PAYMENT,
    ),
    **dict.fromkeys(
        ("milestone.submitted", "milestone.approved", "milestone.rejected", "milestone.escalated", "milestone.overdue"),
        _MILESTONE,
    ),
    "release.completed": ("metrics", "startups", "milestones", "contracts", "funding", "investments", "activity"),
    "payout.sent": ("activity",),
    "distribution.completed": ("metrics", "investments", "activity"),
    **dict.fromkeys(
        ("deal.created", "deal.agreed", "deal.abandoned", "deal.summary_ready", "deal.summary_confirmed"), _DEAL
    ),
    **dict.fromkeys(("startup.published", "startup.updated"), ("startups",)),
    "progress.updated": ("progress", "investments"),
    **dict.fromkeys(
        ("integration.connected", "integration.disconnected", "integration.error", "integration.token_expired"),
        ("progress",),
    ),
}
