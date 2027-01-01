"""Limits and vocabulary of the marketplace (module.md sections 6 and 7)."""

from crowdraise.files.policy import JPEG, PNG

CURRENCY = "USD"

TITLE_MIN, TITLE_MAX = 5, 80
DESCRIPTION_MAX = 5_000
SAMPLES_MAX = 5
SAMPLE_TEXT_MAX = 5_000  # the spec caps the number of samples, not their length; same limit as a description

MAX_PRICE_MINOR = 1_000_000  # the minimum is the setting MKT_MIN_PRICE_MINOR
MIN_RUN_FEE_MINOR, MAX_RUN_FEE_MINOR = 10, 100_000

TOOLS = ("web_search", "content_generation", "social_post_draft", "email_draft")
PROMPT_MIN, PROMPT_MAX = 20, 8_000
RUN_TOKENS_MIN, RUN_TOKENS_MAX = 256, 8_000

REASON_MIN, REASON_MAX = 10, 2_000  # an Admin's reason to reject or suspend

QUERY_MAX = 100
PILOT_DISPLAY = "free during the pilot"

PAYMENT_KIND = "marketplace_purchase"
PLATFORM_FEE_PCT = 10  # A-09: on the price and on every run fee, half up
REFUND_WINDOW_DAYS = 14
CHECKOUT_EXPIRY_DAYS = 7

CREDIT_KIND = "marketplace_credit"
MIN_TOP_UP_MINOR, MAX_TOP_UP_MINOR = 500, 100_000

RUN_TASK, RUN_PATH, RUN_JOB = "marketplace_agent_run", "/v1/graphs/marketplace-agent", "marketplace.run"
RUN_INPUT_MAX = 20_000  # characters of all inputs together
RUN_CONCURRENT_MAX = 2  # per purchase
RUN_TOKEN_BUDGET = 60_000  # prompt and tool results of one step; the output limit is the seller's

REVIEW_TEXT_MAX = 2_000
HIDE_REASON_MIN, HIDE_REASON_MAX = 10, 500

REF_PAYOUT, REF_REFUND = "seller_payout", "marketplace_refund"  # ref types of ledger entries and money retries
AUTO_ATTEMPTS = 2  # the first try and one automatic retry (A-23)
ADMIN_AREA = "marketplace"

PACKAGE_KIND = "agent_package"
IMAGE_KIND = "other"  # this kind also allows PDF, so the type is checked too
IMAGE_MIMES = (PNG, JPEG)
