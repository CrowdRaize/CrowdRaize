"""Real-time publishing (PLAT-F15). Core publishes to Redis `rt:<channel>`; the gateway relays it to browsers.

    rt.publish("user:<uuid>", "job.progress", {"job_id": "..."})     # after commit, best effort

Later modules plug in the rule that says who may subscribe to their channels:

    rt.register_authorizer("room", lambda user_id, channel: ...)
"""

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import redis
import structlog
from django.conf import settings
from django.db import transaction

logger = structlog.get_logger(__name__)

CHANNEL_PATTERN = re.compile(r"^[a-z]+:[0-9a-f-]{36}(:party:(founder|investor))?$")
TYPE_PATTERN = re.compile(r"^[a-z_]+(\.[a-z_]+)+$")
SINGLE_WORD_TYPES = frozenset({"typing", "read"})  # room presence events (NEGO-F03); every other type is <noun>.<verb>
MAX_PAYLOAD_BYTES = 64 * 1024
PREFIXES = ("user", "dashboard", "room", "contract", "progress")
REDIS_PREFIX = "rt:"

Authorizer = Callable[[UUID, str], bool]
_authorizers: dict[str, Authorizer] = {}
_client: redis.Redis | None = None
_client_url: str | None = None


def _redis() -> redis.Redis:
    global _client, _client_url
    url = str(settings.REDIS_URL)
    if _client is None or _client_url != url:
        _client = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        _client_url = url
    return _client


def validate_channel(channel: str) -> str:
    if not CHANNEL_PATTERN.fullmatch(channel) or channel.split(":", 1)[0] not in PREFIXES:
        raise ValueError(f"invalid real-time channel {channel!r}")
    return channel


def build_message(channel: str, type: str, data: dict[str, object]) -> str:  # noqa: A002 - name fixed by the spec
    validate_channel(channel)
    if type not in SINGLE_WORD_TYPES and not TYPE_PATTERN.fullmatch(type):
        raise ValueError(f"invalid real-time message type {type!r}; expected <noun>.<past_verb>")
    ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    text = json.dumps({"channel": channel, "type": type, "data": data, "ts": ts}, separators=(",", ":"), default=str)
    if len(text.encode()) > MAX_PAYLOAD_BYTES:
        raise ValueError("real-time message is larger than 64 KB")
    return text


def _send(channel: str, text: str) -> None:
    try:
        _redis().publish(REDIS_PREFIX + channel, text)
    except (redis.RedisError, OSError) as exc:
        logger.error("rt.publish_failed", channel=channel, error=type(exc).__name__)


def publish(channel: str, type: str, data: dict[str, object]) -> None:  # noqa: A002 - name fixed by the spec
    """Publish after the surrounding transaction commits (at once outside one). Redis failures are logged only."""
    text = build_message(channel, type, data)
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(lambda: _send(channel, text))
    else:
        _send(channel, text)


def register_authorizer(prefix: str, fn: Authorizer) -> None:
    if prefix not in PREFIXES:
        raise ValueError(f"unknown real-time prefix {prefix!r}")
    _authorizers[prefix] = fn


def clear_authorizers() -> None:
    """Back to the built-ins (tests)."""
    _authorizers.clear()
    _register_builtins()


def _same_user(user_id: UUID, channel: str) -> bool:
    return channel.split(":", 1)[1] == str(user_id)


def _register_builtins() -> None:
    _authorizers["user"] = _same_user
    _authorizers["dashboard"] = _same_user


_register_builtins()


TOKEN_REVOKED = "token_revoked"  # noqa: S105 - a reason code, not a secret


def authorize_detailed(user_id: UUID, channel: str, tv: int | None = None) -> tuple[bool, str | None]:
    """May this user subscribe to the channel? Returns `(allowed, reason)`; `reason` is `token_revoked` when the
    caller's token version `tv` no longer matches the user's (logout-all, password change, suspension). A missing `tv`
    is treated as current. Unknown prefix, bad name, unknown or inactive user: `(False, None)`; never raises."""
    from crowdraise.accounts.models import User, UserStatus

    if not CHANNEL_PATTERN.fullmatch(channel):
        return False, None
    authorizer = _authorizers.get(channel.split(":", 1)[0])
    if authorizer is None:
        return False, None
    row = User.objects.filter(pk=user_id).values_list("status", "token_version").first()
    if row is None:
        return False, None
    status, token_version = row
    if tv is not None and tv != token_version:
        return False, TOKEN_REVOKED
    if status in (UserStatus.SUSPENDED, UserStatus.DEACTIVATED):
        return False, None
    return bool(authorizer(user_id, channel)), None


def authorize(user_id: UUID, channel: str) -> bool:
    """`authorize_detailed` without the reason."""
    return authorize_detailed(user_id, channel)[0]
