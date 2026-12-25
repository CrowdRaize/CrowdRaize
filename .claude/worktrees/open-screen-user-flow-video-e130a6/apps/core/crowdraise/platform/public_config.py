"""Pieces of `GET /api/v1/config` that are computed rather than stored: the payment provider name, the support
address, the AI budget state and feature values contributed by other modules (`register_public_feature`).

Nothing here may expose a secret, an amount, a percentage or a budget value."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = structlog.get_logger(__name__)

BUDGET_CACHE_KEY = "platform:config:ai_budget_level"
BUDGET_CACHE_SECONDS = 30
PAUSED_LEVELS = frozenset({"degrade_1", "degrade_2", "essential_only"})
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

PublicFeature = Callable[[], Any]
_features: dict[str, PublicFeature] = {}


def register_public_feature(name: str, fn: PublicFeature) -> None:
    """Add `features[name] = fn()` to the public config. `fn` must return a JSON-safe value and no secrets. If it
    raises, the key is left out and the error is logged; the config endpoint never fails because of a hook."""
    _features[name] = fn


def payment_provider(modes: dict[str, str]) -> str:
    """`stripe` when payments run for real (Stripe is the only real payment provider), else `fake`."""
    return "stripe" if modes.get("payments") == "real" else "fake"


def support_email() -> str | None:
    value = str(getattr(settings, "SUPPORT_EMAIL", "") or "").strip()
    return value if _EMAIL.match(value) else None


def _next_month_start(now: datetime) -> datetime:
    current = now.astimezone(UTC)
    year, month = (current.year + 1, 1) if current.month == 12 else (current.year, current.month + 1)
    return datetime(year, month, 1, tzinfo=UTC)


def _stored_level() -> str:
    from crowdraise.platform.models import AiBudgetPeriod

    month = f"{timezone.now().astimezone(UTC):%Y-%m}"
    level = AiBudgetPeriod.objects.filter(month=month).values_list("level", flat=True).first()
    return str(level) if level else "normal"


def ai_budget_state() -> dict[str, Any]:
    """`ai_budget_level` (this month's level, `normal` without a period row) and `ai_paused_until` (first instant of
    next month, UTC, while the level limits AI; the same value `ai_paused` errors carry). The level is cached 30 s."""
    level = cache.get(BUDGET_CACHE_KEY)
    if level is None:
        level = _stored_level()
        cache.set(BUDGET_CACHE_KEY, level, BUDGET_CACHE_SECONDS)
    until = _next_month_start(timezone.now()).strftime("%Y-%m-%dT%H:%M:%SZ") if level in PAUSED_LEVELS else None
    return {"ai_budget_level": level, "ai_paused_until": until}


def extra_features() -> dict[str, Any]:
    result = ai_budget_state()
    result["social_providers"] = []  # default until AUTH-F06 registers the real list
    for name, fn in _features.items():
        try:
            result[name] = fn()
        except Exception:
            logger.warning("config.public_feature_failed", feature=name, exc_info=True)
            result.pop(name, None)
    return result
