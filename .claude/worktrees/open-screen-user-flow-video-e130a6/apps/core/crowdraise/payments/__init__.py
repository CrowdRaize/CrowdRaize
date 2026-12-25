"""Payments (FUND-F02): `from crowdraise import payments; payments.provider().create_payment_request(...)`.

Import-safe before apps are ready. The fake's simulation helpers are in `crowdraise.payments.testing`.
"""

from typing import Any

__all__ = ["InvalidSignature", "PaymentProvider", "StaleEvent", "provider"]


def __getattr__(name: str) -> Any:
    if name == "provider":
        from crowdraise.payments.services import provider

        return provider
    if name == "PaymentProvider":
        from crowdraise.payments.interface import PaymentProvider

        return PaymentProvider
    if name in ("InvalidSignature", "StaleEvent"):
        from crowdraise.payments import errors

        return getattr(errors, name)
    raise AttributeError(name)
