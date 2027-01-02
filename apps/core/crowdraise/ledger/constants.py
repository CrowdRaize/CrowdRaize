"""Ledger constants (FUND-F01). Sign convention (FUND-A7): positive = debit, negative = credit, Σ per entry = 0."""

ACCOUNT_KINDS = (
    "investor_clearing",
    "held_payments",
    "founder_payable",
    "investor_payable",
    "platform_fees",
    "provider_clearing",
    "distribution_clearing",
    "marketplace_payable",
    "user_credits",
    "processing_costs",
)
OWNER_TYPES = ("platform", "contract", "user", "startup", "distribution", "purchase")
ENTRY_KINDS = (
    "payment_in",
    "return_reversal",
    "fee",
    "release",
    "refund",
    "payout",
    "distribution_in",
    "transfer_out",
    "reversal",
    "adjustment",
    "credit_topup",  # MKT-F06
    "credit_spend",  # MKT-F06 and F07
)
# Model label → owner_type, for `ledger.account(kind, <model instance>)`.
OWNER_TYPE_BY_MODEL = {"accounts.user": "user", "startups.startup": "startup", "contracts.contract": "contract"}
MEMO_MAX = 200
