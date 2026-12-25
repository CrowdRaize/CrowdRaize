"""Deal room client messages (NEGO-F03): the gateway is a typed forwarder; Core validates and stores everything."""

import re
import time

from app.core_client import CoreUnavailable
from app.user_token import UserClaims
from app.ws import Session, _client_handlers, current_session, register_client_handler, register_connect_handler

TYPING_THROTTLE_S = 3.0
ALLOWED_FIELDS = {
    "message.send": {"type", "body", "client_id"},
    "typing": {"type"},
    "read": {"type", "seq"},
}
DEAL_ID = re.compile(r"^room:([0-9a-f-]{36})$")


async def _forward(claims: UserClaims, channel: str, message: dict[str, object]) -> None:
    session = current_session.get()
    kind = str(message.get("type"))
    match = DEAL_ID.fullmatch(channel)
    if match is None or session.core is None:  # party channels and other prefixes ignore these events
        return
    client_id = message.get("client_id")
    unknown = set(message) - ALLOWED_FIELDS[kind]
    if unknown:
        return await session.send_error(kind, "validation_error", "Unknown fields in message.", client_id)
    if kind == "typing":
        now = time.monotonic()
        if now - session.last_typing < TYPING_THROTTLE_S:
            return
        session.last_typing = now
    data = {key: value for key, value in message.items() if key != "type"}
    try:
        response = await session.core.call(
            "POST",
            f"/internal/deals/{match.group(1)}/ws-event",
            claims.user_id,
            json={"user_id": str(claims.user_id), "type": kind, "data": data},
        )
    except CoreUnavailable:
        return await session.send_error(kind, "unavailable", "Try again in a moment.", client_id)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200:
        error = body.get("error", {}) if isinstance(body, dict) else {}
        return await session.send_error(
            kind, str(error.get("code", "error")), str(error.get("message", "Request failed.")), client_id
        )
    if kind == "message.send" and isinstance(body, dict) and "ack" in body:
        await session.send_json({"type": "message.ack", "data": body["ack"]})


async def _on_connect(session: Session) -> None:
    match = DEAL_ID.fullmatch(session.channel)
    if match is None or session.core is None:
        return
    try:
        response = await session.core.call(
            "GET", f"/internal/deals/{match.group(1)}/sync?user_id={session.claims.user_id}", session.claims.user_id
        )
    except CoreUnavailable:
        return
    if response.status_code == 200:
        await session.send_json({"type": "sync.required", "data": response.json()})


def register() -> None:
    """Idempotent: a handler someone else registered for the same type is left alone."""
    for kind in ALLOWED_FIELDS:
        if kind not in _client_handlers:
            register_client_handler(kind, _forward)
    register_connect_handler("room", _on_connect)


__all__ = ["register"]
