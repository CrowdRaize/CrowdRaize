"""`CR-Signature: t=<unix>,v1=<hex>`, hex = HMAC-SHA256(PAYMENT_WEBHOOK_SECRET, f"{t}.{body}") (FUND-A9).

Used by the fake provider (sign and verify) and the simulation helpers. The secret and header are never logged.
"""

import hashlib
import hmac
import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime

from django.conf import settings

from crowdraise.payments.errors import InvalidSignature, StaleEvent
from crowdraise.payments.types import ProviderEvent
from crowdraise.platform.errors import DomainError

HEADER = "CR-Signature"
TOLERANCE_S = 300  # default of settings.PAYMENT_WEBHOOK_TOLERANCE_SECONDS


def _digest(timestamp: int, body: bytes) -> str:
    message = f"{timestamp}.".encode() + body
    return hmac.new(settings.PAYMENT_WEBHOOK_SECRET.encode(), message, hashlib.sha256).hexdigest()


def sign(body: bytes, *, timestamp: int | None = None) -> dict[str, str]:
    t = int(time.time()) if timestamp is None else timestamp
    return {HEADER: f"t={t},v1={_digest(t, body)}"}


def _header(headers: Mapping[str, str]) -> str:
    for key, value in headers.items():
        if key.lower() == HEADER.lower():
            return value
    return ""


def _parse(value: str) -> tuple[int, str]:
    parts = dict(item.split("=", 1) for item in value.split(",") if "=" in item)
    try:
        return int(parts["t"]), parts["v1"]
    except (KeyError, ValueError):
        raise InvalidSignature() from None


def verify(*, payload: bytes, headers: Mapping[str, str]) -> ProviderEvent:
    """Signature first (`invalid_signature`), then the 5-minute window (`stale_webhook`), then parse the envelope."""
    timestamp, given = _parse(_header(headers))
    if not hmac.compare_digest(_digest(timestamp, payload), given):
        raise InvalidSignature()
    if abs(time.time() - timestamp) > getattr(settings, "PAYMENT_WEBHOOK_TOLERANCE_SECONDS", TOLERANCE_S):
        raise StaleEvent()
    try:
        envelope = json.loads(payload)
        return ProviderEvent(
            id=str(envelope["id"]),
            type=str(envelope["type"]),
            created=datetime.fromtimestamp(int(envelope["created"]), tz=UTC),
            data=dict(envelope.get("data") or {}),
        )
    except (ValueError, KeyError, TypeError):
        raise DomainError("invalid_webhook_payload", "The webhook body is not a valid event.", 400) from None
