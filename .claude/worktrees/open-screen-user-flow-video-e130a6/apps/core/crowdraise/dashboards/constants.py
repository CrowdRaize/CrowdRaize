PITCH_VIEWS_WINDOW_DAYS = 180
CACHE_TTL_SECONDS = 30
FUNDING_SERIES_DAYS = 365
ACTIVITY_LIMIT = 20
CONTRACTS_LIMIT = 50
INVESTMENTS_LIMIT = 100
TIMELINE_LIMIT = 60
RECENT_END_DAYS = 30
OFFERS_PER_STARTUP = 3
OPEN_MILESTONE_STATUSES = ("pending", "submitted", "rejected", "approved", "escalated", "partially_released")
UNPAID_PHASE_STATUSES = ("scheduled", "instructions_sent", "overdue", "failed")
STATE_LABELS = {
    "DRAFT": "in draft",
    "PENDING_SIGNATURES": "waiting for signatures",
    "AWAITING_FUNDING": "waiting for funding",
    "PARTIALLY_FUNDED": "partially funded",
    "COOLING_OFF": "in the cooling-off period",
    "ACTIVE": "active",
    "DISPUTED": "under dispute",
    "COMPLETED": "completed",
    "TERMINATED": "terminated",
}
