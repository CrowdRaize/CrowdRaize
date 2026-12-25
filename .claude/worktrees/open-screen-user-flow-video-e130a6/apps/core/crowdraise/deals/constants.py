"""Wording rules shared by the deal checks, agent and review (LI-11: information only, no investment advice)."""

FORBIDDEN_WORDING = (
    "you should invest",
    "we recommend",
    "recommended for you",
    "best investment",
    "should you invest",
    "i advise you",
    "you must accept",
)
SEVERITIES = ("high", "medium", "low")

# The same patterns the AI service's deal agent guard uses (apps/ai/app/graphs/deal_agent.py): LLM text that matches is
# dropped, never repaired.
RECOMMENDATION_PATTERNS = (
    r"\byou should (invest|back|fund|accept the deal)\b",
    r"\bI (recommend|advise)\b",
    r"\bworth investing\b",
    r"\bdo not invest\b",
    r"\binvest (more|less)\b",
)
