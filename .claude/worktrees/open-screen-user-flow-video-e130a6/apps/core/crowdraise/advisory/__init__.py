"""ADVS seam used by NEGO (ADVS-F04 contract). Stub: only the access-rule registry exists until ADVS is built.

    advisory.register_access_rule(fn)   # fn(user, startup) -> bool; True grants investor_dd access
    advisory.has_access(user, startup)  # True if any registered rule grants it

The real ADVS module keeps these names and applies them after its own published/owner checks.
"""

from collections.abc import Callable
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

AccessRule = Callable[[Any, Any], bool]
_rules: list[AccessRule] = []


def register_access_rule(fn: AccessRule) -> None:
    if fn not in _rules:
        _rules.append(fn)


def has_access(user: Any, startup: Any) -> bool:
    for rule in _rules:
        try:
            if rule(user, startup):
                return True
        except Exception:
            logger.exception("advisory.access_rule_failed", rule=rule.__qualname__)
    return False
