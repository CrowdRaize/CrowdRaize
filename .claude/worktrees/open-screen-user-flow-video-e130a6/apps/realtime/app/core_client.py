"""Asks Core whether a user may subscribe to a channel (`POST /internal/rt/authorize`)."""

import uuid
from dataclasses import dataclass
from uuid import UUID

import httpx

from app import service_jwt

TOKEN_TTL_S = 60


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str | None = None  # "token_revoked" when the token's `tv` is stale


class CoreUnavailable(Exception):  # noqa: N818 - reads better than CoreUnavailableError at call sites
    """Core did not answer in time or answered with an error. The socket closes with 1013."""


class CoreClient:
    def __init__(self, base_url: str, timeout_s: float, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_s, transport=transport)

    async def authorize(self, user_id: UUID, channel: str, tv: int) -> Decision:
        token = service_jwt.mint("realtime", "core", str(user_id), str(uuid.uuid4()), ttl=TOKEN_TTL_S)
        try:
            response = await self._http.post(
                "/internal/rt/authorize",
                json={"user_id": str(user_id), "channel": channel, "tv": tv},
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise CoreUnavailable(type(exc).__name__) from None
        if response.status_code != 200:
            raise CoreUnavailable(f"status {response.status_code}")
        try:
            body = response.json()
            allowed = body["allowed"] is True
            reason = body.get("reason")
            return Decision(allowed, reason if isinstance(reason, str) else None)
        except (ValueError, KeyError, TypeError):
            raise CoreUnavailable("unreadable answer") from None

    async def call(
        self, method: str, path: str, user_id: UUID, *, json: dict[str, object] | None = None
    ) -> httpx.Response:
        """A service-authenticated request to an internal Core endpoint. Core being down raises `CoreUnavailable`."""
        token = service_jwt.mint("realtime", "core", str(user_id), str(uuid.uuid4()), ttl=TOKEN_TTL_S)
        try:
            return await self._http.request(method, path, json=json, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise CoreUnavailable(type(exc).__name__) from None

    async def aclose(self) -> None:
        await self._http.aclose()
