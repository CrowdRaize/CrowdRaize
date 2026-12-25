"""MATCH-F04 engagement registry: decouples MATCH from NEGO."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from typing import Any
from uuid import UUID

import structlog

logger = structlog.get_logger(__name__)

EngagementProvider = Callable[[Any, list[UUID]], dict[UUID, str]]
STATES = ("contracted", "abandoned", "none")
_providers: list[EngagementProvider] = []


def _provider_list() -> list[EngagementProvider]:
    pkg = sys.modules.get("crowdraise.matching")
    if pkg is not None and hasattr(pkg, "_providers"):
        providers: list[EngagementProvider] = pkg._providers
        return providers
    return _providers


def register_engagement_provider(fn: EngagementProvider) -> None:
    """Register the active engagement provider. Replaces any previously registered provider."""
    providers = _provider_list()
    if providers:
        if providers == [fn]:
            return
        logger.warning(
            "matching.engagement_provider_replaced",
            previous=providers[0].__qualname__,
            current=fn.__qualname__,
        )
        providers.clear()
    providers.append(fn)


def engagement_state(investor: Any, startup_ids: Iterable[UUID]) -> dict[UUID, str]:
    """Return engagement state ('contracted' | 'abandoned' | 'none') for each startup ID."""
    ids = list(startup_ids)
    result = dict.fromkeys(ids, "none")
    if not ids:
        return result
    for provider in _provider_list():
        try:
            states = provider(investor, ids)
        except Exception:
            logger.exception("matching.engagement_provider_failed", provider=provider.__qualname__)
            continue
        for startup_id, state in states.items():
            if state in STATES and result.get(startup_id) == "none":
                result[startup_id] = state
    return result
