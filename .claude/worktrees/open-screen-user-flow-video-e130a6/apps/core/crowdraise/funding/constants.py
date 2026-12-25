"""Funding constants (FUND-F03)."""

from crowdraise.contracts import constants as cc

# Held payment ("escrow" in older spec versions; renamed in spec v1.5).
CREATING = "creating"
OPEN = "open"
CLOSED = "closed"
HELD_STATUSES = (CREATING, OPEN, CLOSED)

PROVIDER_STRIPE_TREASURY = "stripe_treasury"
PROVIDER_FAKE = "fake"
HELD_PROVIDERS = (PROVIDER_STRIPE_TREASURY, PROVIDER_FAKE)

# Contract states that must have a held payment (the backfill command fills gaps).
HELD_REQUIRED_STATES = (cc.AWAITING_FUNDING, cc.PARTIALLY_FUNDED, cc.COOLING_OFF, cc.ACTIVE, cc.DISPUTED)
# Entering one of these closes the held payment once its balance is 0.
CLOSING_STATES = (cc.COMPLETED, cc.TERMINATED)
# Admin permission areas that may read a contract's held payment.
ADMIN_READ_AREAS = frozenset({"contracts", "monitoring"})

# Funding phases (FUND-F04).
SCHEDULED = "scheduled"
INSTRUCTIONS_SENT = "instructions_sent"
PAID = "paid"
OVERDUE = "overdue"
FAILED = "failed"
CANCELLED = "cancelled"
REFUNDED = "refunded"
PHASE_STATUSES = (SCHEDULED, INSTRUCTIONS_SENT, PAID, OVERDUE, FAILED, CANCELLED, REFUNDED)
# Statuses from which instructions can be (re)issued.
ISSUABLE = (SCHEDULED, INSTRUCTIONS_SENT, FAILED, OVERDUE)
# Unpaid statuses that a TERMINATED contract cancels.
CANCELLABLE = (SCHEDULED, INSTRUCTIONS_SENT, OVERDUE, FAILED)
FAILURE_KINDS = ("failed", "returned")
BLOCKED_REASONS = ("country_required", "country_not_supported", "state_required", "accreditation_required")

# Contract states in which a phase can be paid.
FUNDING_STATES = (cc.AWAITING_FUNDING, cc.PARTIALLY_FUNDED)

LUMP_SUM_DUE_DAYS = 14  # module rule 5
PHASE_OPENS_DAYS_BEFORE_DUE = 7  # module rule 14
REQUEST_REUSE_MARGIN_MINUTES = 5  # a live request expiring later than this is reused
FUNDING_METHOD = "ach_debit"
PAYMENT_METHODS = ("us_bank_account",)  # what the hosted checkout offers (FE copy)
HOLD_SOURCE = "funding"

# Treasury moves (FUND-F07): money of a paid phase moves into the contract's financial account.
MOVE_IN = "in"
MOVE_OUT_REVERSAL = "out_reversal"
MOVE_DIRECTIONS = (MOVE_IN, MOVE_OUT_REVERSAL)
MOVE_PENDING = "pending"
MOVE_SUCCEEDED = "succeeded"
MOVE_FAILED = "failed"
MOVE_CANCELLED = "cancelled"
MOVE_STATUSES = (MOVE_PENDING, MOVE_SUCCEEDED, MOVE_FAILED, MOVE_CANCELLED)
AUTO_ATTEMPTS = 2  # the first try plus one automatic retry (module rule 12)
STUCK_MOVE_MINUTES = 10  # the safety net re-enqueues moves untouched for this long

# Money retry requests (FUND-A5): shared by FUND, MILE, DIST, MKT and ADMN.
RETRY_KINDS = ("refund", "payout", "transfer", "dispute_apply")
RETRY_AWAITING = "awaiting_confirmation"
RETRY_RETRIED = "retried"
RETRY_CANCELLED = "cancelled"
RETRY_STATUSES = (RETRY_AWAITING, RETRY_RETRIED, RETRY_CANCELLED)
REASON_MIN, REASON_MAX = 10, 2000

# Unmatched payments (FUND-F07).
UNMATCHED_REASONS = ("unknown_reference", "amount_mismatch", "currency_mismatch", "superseded_request", "already_paid")
UNMATCHED_OPEN = "open"
UNMATCHED_APPLIED = "applied"
UNMATCHED_REFUNDED = "refunded"
UNMATCHED_DISMISSED = "dismissed"
UNMATCHED_STATUSES = (UNMATCHED_OPEN, UNMATCHED_APPLIED, UNMATCHED_REFUNDED, UNMATCHED_DISMISSED)

# ACH returns (module rule 15): text shown to the investor per NACHA return code.
RETURN_TEXT = {
    "R01": "Your bank returned this payment after it cleared: insufficient funds.",
    "R02": "Your bank returned this payment after it cleared: the account is closed.",
    "R03": "Your bank returned this payment after it cleared: no account was found.",
    "R10": "Your bank returned this payment after it cleared: the debit was not authorized.",
}
DEFAULT_RETURN_TEXT = "Your bank returned this payment."
RETURN_HOLD_REASON = "ach_return_after_funding"

# Phase deadlines (FUND-F08).
PAYABLE_WITH_REQUEST = (INSTRUCTIONS_SENT, OVERDUE)  # statuses whose live payment request can be reused or shown
DEADLINE_STATUSES = (SCHEDULED, INSTRUCTIONS_SENT, FAILED, OVERDUE)  # phases the deadline run looks at
REMINDER_STATUSES = (INSTRUCTIONS_SENT, FAILED)  # plus `scheduled` with a `blocked_reason`
REMINDER_POINTS = (("d-3", 3, "in 3 days"), ("d-1", 1, "tomorrow"), ("d0", 0, "today"))  # key, days before D, words
REMINDER_LOOKAHEAD_DAYS = 4  # phases due later than this need nothing from a run
DEFAULT_REASON = "funding_default"

# Refunds (FUND-F09).
REFUND_REASONS = ("termination", "cooling_off_cancellation", "failed_funding", "dispute_decision", "admin")
REFUND_PENDING = "pending"
REFUND_SUCCEEDED = "succeeded"
REFUND_FAILED = "failed"
REFUND_STATUSES = (REFUND_PENDING, REFUND_SUCCEEDED, REFUND_FAILED)
REFUND_OPEN = (REFUND_PENDING, REFUND_FAILED)  # reserved: not yet in the ledger, may still be paid out
# Phases whose money can be refunded: paid ones, and cancelled ones that took a late payment (`provider_ref` set).
REFUNDABLE_PHASE_STATUSES = (PAID, CANCELLED)
