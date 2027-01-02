"""The `push` provider: FCM HTTP v1 (real) and a recording fake."""

import json
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
import structlog
from django.conf import settings

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError

logger = structlog.get_logger(__name__)

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


UNREGISTERED = "unregistered"  # the app was removed or the token replaced: never send to it again
REJECTED = "rejected"

# The app creates these Android channels (`MainActivity.kt`), so users can switch each kind in the phone's settings.
_CHANNELS = {
    "messages": ("deal",),
    "money": ("phase", "payment", "refund", "transfer", "release", "payout", "payout_account", "distribution"),
    "contracts": ("contract", "cooling_off", "milestone", "dispute", "pnl"),
}
_CHANNEL_BY_PREFIX = {prefix: channel for channel, prefixes in _CHANNELS.items() for prefix in prefixes}


def android_channel(event_type: str) -> str:
    return _CHANNEL_BY_PREFIX.get(event_type.split(".", 1)[0], "general")


@dataclass(frozen=True)
class PushResult:
    token: str
    message_id: str | None = None
    error: str | None = None


class PushProvider:
    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[PushResult]:
        """Send to every device token; returns one result per token. Raises when the service itself is down."""
        raise NotImplementedError


class FakePush(PushProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.failing: dict[str, str] = {}

    def fail_token(self, token: str, error: str = UNREGISTERED) -> None:
        self.failing[token] = error

    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[PushResult]:
        self.calls.append(("send", {"tokens": list(tokens), "title": title, "body": body, "data": data}))
        return [
            PushResult(token, error=self.failing[token])
            if token in self.failing
            else PushResult(token, message_id=f"fake-push-{i}")
            for i, token in enumerate(tokens)
        ]


class FcmPush(PushProvider):
    """Service-account OAuth (a signed JWT exchanged for an access token), then one `messages:send` call per token."""

    def __init__(self) -> None:
        self._http = providers.http_client("push")
        self._access: tuple[str, float] | None = None

    def _account(self) -> dict[str, str]:
        raw = str(settings.FCM_SERVICE_ACCOUNT_JSON)
        if not raw or not settings.FCM_PROJECT_ID:
            raise ProviderError("FCM is not configured")
        try:
            account: dict[str, str] = json.loads(raw)
            account["client_email"], account["private_key"]  # noqa: B018 - fail early when a field is missing
        except (ValueError, KeyError, TypeError):
            raise ProviderError("FCM_SERVICE_ACCOUNT_JSON is invalid") from None
        return account

    def _token(self) -> str:
        if self._access and self._access[1] > time.time() + 60:
            return self._access[0]
        account = self._account()
        now = int(time.time())
        assertion = jwt.encode(
            {
                "iss": account["client_email"],
                "scope": FCM_SCOPE,
                "aud": "https://oauth2.googleapis.com/token",
                "iat": now,
                "exp": now + 3600,
            },
            account["private_key"],
            algorithm="RS256",
        )
        try:
            response = self._http.post(
                "https://oauth2.googleapis.com/token",
                data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
            )
            response.raise_for_status()
            body = response.json()
            self._access = (str(body["access_token"]), time.time() + int(body.get("expires_in", 3600)))
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise ProviderError("FCM authentication failed") from exc
        return self._access[0]

    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[PushResult]:
        access = self._token()
        url = f"https://fcm.googleapis.com/v1/projects/{settings.FCM_PROJECT_ID}/messages:send"
        results: list[PushResult] = []
        content = {
            "notification": {"title": title, "body": body},
            "data": data,
            "android": {"notification": {"channel_id": android_channel(data.get("type", ""))}},
        }
        for token in tokens:
            message = {"message": {"token": token, **content}}
            try:
                response = self._http.post(url, headers={"Authorization": f"Bearer {access}"}, json=message)
            except httpx.HTTPError as exc:
                raise ProviderError("FCM is unreachable") from exc
            if response.status_code >= 500 or response.status_code == 429:
                raise ProviderError(f"FCM answered {response.status_code}")
            if response.status_code < 300:
                results.append(PushResult(token, message_id=str(response.json().get("name", ""))))
                continue
            # A 4xx for one token must not fail the whole delivery.
            error = UNREGISTERED if _is_dead_token(response) else REJECTED
            if error == REJECTED:
                logger.warning("notifications.push_rejected", status=response.status_code)
            results.append(PushResult(token, error=error))
        return results


def _is_dead_token(response: httpx.Response) -> bool:
    """FCM's `UNREGISTERED`, or a 400 that names the token. A 400 for anything else is a mistake in our message, and
    must not cost every user their devices."""
    try:
        details = response.json()["error"].get("details", [])
        return any(
            detail.get("errorCode") == "UNREGISTERED"
            or any(v.get("field") == "message.token" for v in detail.get("fieldViolations", []))
            for detail in details
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def register_provider() -> None:
    providers.register("push", interface=PushProvider, real=FcmPush, fake=FakePush, timeout_s=10.0)
