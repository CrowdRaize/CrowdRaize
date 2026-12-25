from typing import cast

from crowdraise.payments.interface import PaymentProvider
from crowdraise.platform import providers


def provider() -> PaymentProvider:
    """The payments provider behind its `GuardedProvider` (circuit breaker, timing log); fake or real by config.

    `PROVIDER_PAYMENTS=real` raises `ProviderNotConfigured` (503) until the Stripe adapter is registered.
    """
    return cast(PaymentProvider, providers.get("payments"))
