"""Access tokens: short-lived HS256 JWTs. Roles, status and email are never put in a token (module rule 6)."""

import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import jwt
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed

from crowdraise.accounts.models import User
from crowdraise.auth.errors import TokenExpired

ALGORITHM = "HS256"
TOKEN_TYPE = "access"  # noqa: S105 - the `typ` claim value, not a secret
LEEWAY_SECONDS = 10
REQUIRED_CLAIMS = ("sub", "jti", "tv", "fam", "typ", "iat", "exp")
SIGN_IN_AGAIN = "Sign in again."


def mint_access(user: User, *, family_id: UUID) -> tuple[str, int]:
    """Return `(token, expires_in_seconds)`. `fam` ties the token to the refresh family of its session."""
    ttl = int(settings.AUTH_ACCESS_TTL_SECONDS)
    issued = int(datetime.now(UTC).timestamp())
    claims: dict[str, Any] = {
        "sub": str(user.pk),
        "jti": str(uuid.uuid4()),
        "tv": user.token_version,
        "fam": str(family_id),
        "typ": TOKEN_TYPE,
        "iat": issued,
        "exp": issued + ttl,
    }
    return jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=ALGORITHM), ttl


def decode_access(token: str) -> dict[str, Any]:
    """Verify signature, expiry (10 s leeway), type and required claims; return the claims.

    Raises `TokenExpired` (401 `token_expired`) for an expired token and `AuthenticationFailed` (401 `unauthenticated`)
    for every other failure, without saying which check failed.
    """
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.JWT_SIGNING_KEY,
            algorithms=[ALGORITHM],
            leeway=LEEWAY_SECONDS,
            options={"require": list(REQUIRED_CLAIMS)},
        )
    except jwt.ExpiredSignatureError:
        raise TokenExpired from None
    except jwt.InvalidTokenError:
        raise AuthenticationFailed(SIGN_IN_AGAIN) from None
    if claims.get("typ") != TOKEN_TYPE or not isinstance(claims.get("tv"), int):
        raise AuthenticationFailed(SIGN_IN_AGAIN)
    try:
        UUID(str(claims["sub"]))
        UUID(str(claims["fam"]))
    except ValueError:
        raise AuthenticationFailed(SIGN_IN_AGAIN) from None
    return claims
