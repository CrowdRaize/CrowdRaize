"""Core -> poc-runtime refresh provider client (POC-F06)."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from crowdraise.platform import providers, service_jwt
from crowdraise.platform.middleware import REQUEST_ID_HEADER, current_request_id
from crowdraise.platform.providers import ProviderError

PROVIDER_NAME = "poc_runtime"
TIMEOUT_S = 10.0
TOKEN_TTL_S = 60


class RuntimeClient:
    """Interface for the `poc_runtime` provider."""

    def refresh(self, poc_id: str) -> None:
        raise NotImplementedError


class HttpRuntimeClient(RuntimeClient):
    """POSTs `{POC_RUNTIME_URL}/internal/snapshots/{poc_id}/refresh` with a Core service JWT."""

    def __init__(self) -> None:
        self._http = providers.http_client(PROVIDER_NAME)

    def refresh(self, poc_id: str) -> None:
        rid = current_request_id() or "no-request"
        token = service_jwt.mint("core", "poc-runtime", "system", rid, ttl=TOKEN_TTL_S)
        headers = {"Authorization": f"Bearer {token}"}
        if current_request_id():
            headers[REQUEST_ID_HEADER] = rid
        url = f"{str(settings.POC_RUNTIME_URL).rstrip('/')}/internal/snapshots/{poc_id}/refresh"
        try:
            response = self._http.post(url, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError("PoC runtime is unreachable.") from exc
        if response.status_code >= 400:
            raise ProviderError(f"PoC runtime refresh returned {response.status_code}.")


class FakeRuntimeClient(RuntimeClient):
    """Deterministic fake recording refresh calls; supports `fail_next` for retry testing."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail_next: int = 0

    def refresh(self, poc_id: str) -> None:
        self.calls.append(poc_id)
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ProviderError("Simulated PoC runtime refresh failure.")


def register_provider() -> None:
    try:
        providers.register(
            PROVIDER_NAME,
            interface=RuntimeClient,
            real=HttpRuntimeClient,
            fake=FakeRuntimeClient,
            timeout_s=TIMEOUT_S,
        )
    except ValueError:
        pass


def refresh(poc_id: str) -> None:
    """Ask poc-runtime to invalidate its cached snapshot/upgrade config for `poc_id`."""
    client: Any = providers.get(PROVIDER_NAME)
    client.refresh(poc_id)
