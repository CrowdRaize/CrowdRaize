"""Confidence and routing (module rule 4, spec M4 item 4). Pure, so MENT reuses them."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.config import Settings


def confidence(similarities: list[float]) -> float:
    """0.7 x best + 0.3 x mean of the best three, rounded half-up to 3 decimals; 0.0 without hits."""
    if not similarities:
        return 0.0
    best = sorted(similarities, reverse=True)[:3]
    value = 0.7 * best[0] + 0.3 * (sum(best) / len(best))
    return float(Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def route(score: float, threshold: float | None = None) -> Literal["kb", "web"]:
    limit = Settings().rag_confidence_threshold if threshold is None else threshold
    return "kb" if score >= limit else "web"
