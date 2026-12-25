"""Short-lived service-to-service JWTs (HS256, shared key ring).

This file is COPIED into every service (Core: `crowdraise/platform/service_jwt.py`, AI: `app/service_jwt.py`) so each
service builds and deploys on its own. Keep the copies byte-identical; the test vectors in both services check it.
"""

import base64
import json
import re
import time
import uuid
from dataclasses import dataclass

import jwt

ALGORITHM = "HS256"
KEY_BYTES = 32
MAX_LIFETIME_S = 300
LEEWAY_S = 10
DEFAULT_TTL_S = 120
KID_PATTERN = re.compile(r"^[a-z0-9]{1,16}$")
_REQUIRED = ("iss", "aud", "sub", "iat", "exp", "jti", "rid")


class ServiceJWTConfigError(ValueError):
    """`SERVICE_JWT_KEYS` / `SERVICE_JWT_ACTIVE_KID` are unusable. The message never contains key material."""


class InvalidServiceToken(Exception):  # noqa: N818 - public name fixed by the spec
    """The token was rejected. The message is deliberately generic: callers must not say which check failed."""

    def __init__(self) -> None:
        super().__init__("invalid service token")


@dataclass(frozen=True)
class Claims:
    iss: str
    aud: str
    sub: str
    rid: str
    task: str | None
    iat: int
    exp: int
    jti: str
    kid: str


_keys: dict[str, bytes] = {}
_active_kid = ""


def load_keyring(raw_keys: str, active_kid: str) -> tuple[dict[str, bytes], str]:
    """Validate `SERVICE_JWT_KEYS` (JSON object kid -> base64 32-byte secret) and the active kid."""
    try:
        parsed = json.loads(raw_keys)
    except ValueError:
        raise ServiceJWTConfigError("SERVICE_JWT_KEYS must be a JSON object of key id to base64 secret.") from None
    if not isinstance(parsed, dict) or not parsed:
        raise ServiceJWTConfigError("SERVICE_JWT_KEYS must be a non-empty JSON object of key id to base64 secret.")
    keys: dict[str, bytes] = {}
    for kid, encoded in parsed.items():
        if not isinstance(kid, str) or not KID_PATTERN.fullmatch(kid):
            raise ServiceJWTConfigError("SERVICE_JWT_KEYS key ids must match [a-z0-9]{1,16}.")
        try:
            secret = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) else b""
        except ValueError:
            raise ServiceJWTConfigError(f"SERVICE_JWT_KEYS key {kid!r} is not valid base64.") from None
        if len(secret) != KEY_BYTES:
            raise ServiceJWTConfigError(f"SERVICE_JWT_KEYS key {kid!r} must decode to exactly {KEY_BYTES} bytes.")
        keys[kid] = secret
    if active_kid not in keys:
        raise ServiceJWTConfigError("SERVICE_JWT_ACTIVE_KID must name a key present in SERVICE_JWT_KEYS.")
    return keys, active_kid


def configure(raw_keys: str, active_kid: str) -> None:
    """Install the key ring used by `mint` and `verify` (called once at startup, and by tests)."""
    global _keys, _active_kid  # noqa: PLW0603 - process-wide key ring
    _keys, _active_kid = load_keyring(raw_keys, active_kid)


def mint(iss: str, aud: str, sub: str, rid: str, task: str | None = None, ttl: int = DEFAULT_TTL_S) -> str:
    """A signed token for `aud`, valid for `ttl` seconds (at most 300), signed with the active key."""
    if not _active_kid:
        raise ServiceJWTConfigError("Service JWT keys are not configured.")
    if not 0 < ttl <= MAX_LIFETIME_S:
        raise ValueError(f"ttl must be between 1 and {MAX_LIFETIME_S} seconds")
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "iat": now,
        "exp": now + ttl,
        "jti": str(uuid.uuid4()),
        "rid": rid,
    }
    if task is not None:
        claims["task"] = task
    return jwt.encode(claims, _keys[_active_kid], algorithm=ALGORITHM, headers={"kid": _active_kid})


def verify(token: str, expected_aud: str, allowed_iss: set[str]) -> Claims:
    """Check kid, signature, audience, issuer, expiry (10 s leeway) and lifetime (<= 300 s).

    Raises `InvalidServiceToken` for any failure.
    """
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if header.get("alg") != ALGORITHM or not isinstance(kid, str) or kid not in _keys:
            raise InvalidServiceToken
        payload = jwt.decode(
            token,
            _keys[kid],
            algorithms=[ALGORITHM],
            audience=expected_aud,
            leeway=LEEWAY_S,
            options={"require": list(_REQUIRED)},
        )
    except jwt.PyJWTError:
        raise InvalidServiceToken from None
    if payload["aud"] != expected_aud:  # a list-valued `aud` is not accepted
        raise InvalidServiceToken
    iss, sub, rid, jti, task = payload["iss"], payload["sub"], payload["rid"], payload["jti"], payload.get("task")
    iat, exp = payload["iat"], payload["exp"]
    if iss not in allowed_iss or not all(isinstance(v, str) and v for v in (iss, sub, rid, jti)):
        raise InvalidServiceToken
    if task is not None and not isinstance(task, str):
        raise InvalidServiceToken
    if not isinstance(iat, int) or not isinstance(exp, int) or exp - iat > MAX_LIFETIME_S or exp <= iat:
        raise InvalidServiceToken
    return Claims(iss=iss, aud=expected_aud, sub=sub, rid=rid, task=task, iat=iat, exp=exp, jti=jti, kid=kid)
