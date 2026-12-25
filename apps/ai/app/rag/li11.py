"""Deterministic detection of requests for investment advice (LI-11, ADVS-A6)."""

import re

LI11_REFUSAL = (
    "I can't tell you whether, which or how much to invest, because I don't give investment advice. "
    "Here is what the available information says:"
)

ADVICE_PATTERNS = (
    r"should i (invest|put|back|fund|buy)",
    r"how much (should|do|would|could) i",
    r"which (startup|company|one) (should|is better|to (pick|choose|back|invest))",
    r"is (it|this|the startup) (a )?(good|worth|safe)( investment| to invest)?",
    r"worth (investing|backing)",
    r"recommend",
    r"would you (invest|back)",
    r"put my money",
)
_ADVICE = re.compile("|".join(ADVICE_PATTERNS), re.IGNORECASE)


def is_advice_request(question: str) -> bool:
    return _ADVICE.search(question) is not None
