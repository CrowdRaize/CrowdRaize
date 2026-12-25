"""The `push` provider: FCM HTTP v1 (real) and a recording fake."""

import json
import time
from typing import Any

import httpx
import jwt
from django.conf import settings

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class PushProvider:
    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[str]:
        """Send to every device token; returns one provider message id per token."""
        raise NotImplementedError


class FakePush(PushProvider):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[str]:
        self.calls.append(("send", {"tokens": list(tokens), "title": title, "body": body, "data": data}))
        return [f"fake-push-{i}" for i, _ in enumerate(tokens)]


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

    def send(self, tokens: list[str], title: str, body: str, data: dict[str, str]) -> list[str]:
        access = self._token()
        url = f"https://fcm.googleapis.com/v1/projects/{settings.FCM_PROJECT_ID}/messages:send"
        ids: list[str] = []
        for token in tokens:
            message = {"message": {"token": token, "notification": {"title": title, "body": body}, "data": data}}
            try:
                response = self._http.post(url, headers={"Authorization": f"Bearer {access}"}, json=message)
            except httpx.HTTPError as exc:
                raise ProviderError("FCM is unreachable") from exc
            if response.status_code >= 500 or response.status_code == 429:
                raise ProviderError(f"FCM answered {response.status_code}")
            if response.status_code < 300:
                ids.append(str(response.json().get("name", "")))
            # A 4xx for one token (unregistered device) must not fail the whole delivery.
        return ids


def register_provider() -> None:
    providers.register("push", interface=PushProvider, real=FcmPush, fake=FakePush, timeout_s=10.0)
