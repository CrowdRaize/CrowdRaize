"""The funding switch (FUND-A2). The only place funding reads `HELD_PAYMENTS_ENABLED`."""

from crowdraise.platform import providers, settings_service
from crowdraise.platform.errors import DomainError


def enabled() -> bool:
    """True when held payments are switched on, or the payments provider is the fake (which works regardless)."""
    return bool(settings_service.get("HELD_PAYMENTS_ENABLED")) or providers.modes().get("payments") == "fake"


def assert_enabled() -> None:
    if not enabled():
        raise DomainError("held_payments_disabled", "Payments aren't switched on yet.", status=409)
