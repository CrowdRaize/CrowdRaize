"""Contract constants (CNTR-F01). The state list is A-08; transitions live in CNTR-F02."""

from datetime import timedelta

RELEASE_AUTHORIZATION_TTL = timedelta(minutes=15)

DRAFT = "DRAFT"
PENDING_SIGNATURES = "PENDING_SIGNATURES"
AWAITING_FUNDING = "AWAITING_FUNDING"
PARTIALLY_FUNDED = "PARTIALLY_FUNDED"
COOLING_OFF = "COOLING_OFF"
ACTIVE = "ACTIVE"
DISPUTED = "DISPUTED"
COMPLETED = "COMPLETED"
TERMINATED = "TERMINATED"

STATES = (
    DRAFT,
    PENDING_SIGNATURES,
    AWAITING_FUNDING,
    PARTIALLY_FUNDED,
    COOLING_OFF,
    ACTIVE,
    DISPUTED,
    COMPLETED,
    TERMINATED,
)
TERMINAL = (COMPLETED, TERMINATED)
# "Committed" (DASH-A4): both parties signed and the contract has not ended.
COMMITTED = (AWAITING_FUNDING, PARTIALLY_FUNDED, COOLING_OFF, ACTIVE, DISPUTED)

LUMP_SUM = "lump_sum"
PHASED = "phased"
FUNDING_MODES = (LUMP_SUM, PHASED)

# "funding" (FUND-F04, F07): set by the system when the signed funding phases do not add up, or when an ACH
# return arrives after the contract left funding; only an Admin clears it.
HOLD_SOURCES = ("ai_review", "admin", "suspension", "payout_challenge", "funding")
DEFAULT_COOLING_OFF_DAYS = 14
MAX_COOLING_OFF_DAYS = 60
SUPPORTED_CURRENCY = "USD"

INSTRUMENT_LABELS = {
    "equity": "Equity",
    "safe": "SAFE",
    "convertible_note": "Convertible note",
    "revenue_share": "Revenue share",
}

ACTOR_KINDS = ("user", "system", "admin", "webhook")
ADMIN_AREAS = ("contracts", "disputes")
