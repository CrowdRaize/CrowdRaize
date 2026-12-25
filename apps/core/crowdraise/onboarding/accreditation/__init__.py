"""Accredited-investor provider interface and its fake (ONBD-F13). No real adapter exists yet (D-36)."""

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from django.conf import settings

METHODS = ("income", "net_worth", "professional_licence", "entity", "third_party_letter")
WEBHOOK_TOLERANCE_SECONDS = 300


class WebhookSignatureError(Exception):
    """The signature does not match, or the payload is not what the provider sends."""


@dataclass(frozen=True)
class StartResult:
    provider_ref: str
    redirect_url: str


@dataclass(frozen=True)
class WebhookEvent:
    event_id: str
    provider_ref: str
    outcome: Literal["verified", "rejected"]
    reason: str | None = None
    letter_ref: str | None = None


class AccreditationProvider(Protocol):
    def start_check(self, *, investor_ref: str, method: str, return_url: str, callback_url: str) -> StartResult: ...

    def verify_webhook(self, *, payload: bytes, signature: str, timestamp: str) -> WebhookEvent: ...

    def methods(self) -> tuple[str, ...]: ...


def sign(payload: bytes, timestamp: str, secret: str | None = None) -> str:
    key = (secret or settings.ACCREDITATION_WEBHOOK_SECRET).encode()
    return hmac.new(key, f"{timestamp}.".encode() + payload, hashlib.sha256).hexdigest()


class FakeAccreditationProvider:
    """Signs and verifies webhooks with HMAC-SHA256 over `"<timestamp>.<payload>"`. `script("pass" | "fail" |
    "delayed")` sets what `simulate_webhook` reports by default; `delayed` means no webhook until one is triggered."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._mode = "pass"

    def script(self, mode: str) -> None:
        if mode not in ("pass", "fail", "delayed"):
            raise ValueError("mode must be pass, fail or delayed")
        self._mode = mode

    def methods(self) -> tuple[str, ...]:
        return METHODS

    def start_check(self, *, investor_ref: str, method: str, return_url: str, callback_url: str) -> StartResult:
        self.calls.append({"investor_ref": investor_ref, "method": method, "return_url": return_url})
        ref = f"fake_{uuid.uuid4().hex}"
        return StartResult(ref, f"{settings.FRONTEND_BASE_URL}/fake-provider/accreditation?ref={ref}")

    def verify_webhook(self, *, payload: bytes, signature: str, timestamp: str) -> WebhookEvent:
        if not hmac.compare_digest(sign(payload, timestamp), signature or ""):
            raise WebhookSignatureError("bad signature")
        try:
            body = json.loads(payload)
            outcome = body["outcome"]
            if outcome not in ("verified", "rejected"):
                raise ValueError(outcome)
            return WebhookEvent(
                event_id=str(body["event_id"]),
                provider_ref=str(body["provider_ref"]),
                outcome=outcome,
                reason=body.get("reason"),
                letter_ref=body.get("letter_ref"),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise WebhookSignatureError("unreadable payload") from exc


def simulate_webhook(
    provider_ref: str, outcome: str | None = None, *, event_id: str | None = None, timestamp: int | None = None
) -> tuple[bytes, dict[str, str]]:
    """Dev and test helper: a signed webhook body and its headers for the fake provider."""
    result = outcome or "verified"
    payload = json.dumps(
        {
            "event_id": event_id or f"evt_{uuid.uuid4().hex}",
            "provider_ref": provider_ref,
            "outcome": result,
            "reason": "Could not confirm accreditation." if result == "rejected" else None,
        }
    ).encode()
    stamp = str(timestamp if timestamp is not None else int(time.time()))
    return payload, {"HTTP_X_SIGNATURE": sign(payload, stamp), "HTTP_X_TIMESTAMP": stamp}
