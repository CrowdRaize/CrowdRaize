"""User access-token verification (AUTH-F08). The same checks Core makes, minus the database ones: `tv` is compared
with the user's `token_version` by Core's `/internal/rt/authorize` at connect time."""

import time
from dataclasses import dataclass
from uuid import UUID

import jwt

IAT_LEEWAY_S = 10
REQUIRED = ["exp", "sub", "tv", "fam", "jti", "iat"]


class InvalidUserToken(Exception):  # noqa: N818 - name chosen to match service_jwt.InvalidServiceToken
    """The token is missing, malformed, expired, or not an access token."""


@dataclass(frozen=True)
class UserClaims:
    user_id: UUID
    exp: int
    tv: int
    family_id: UUID


def verify_user_token(token: str, signing_key: str) -> UserClaims:
    """HS256, `typ="access"`, a UUID `sub` and `fam`, an integer `tv`, `jti`, `iat` (not in the future), `exp`."""
    if not signing_key:
        raise InvalidUserToken("no signing key configured")
    try:
        claims = jwt.decode(token, signing_key, algorithms=["HS256"], options={"require": REQUIRED})
        tv = claims["tv"]
        if claims.get("typ") != "access":
            raise InvalidUserToken("not an access token")
        if isinstance(tv, bool) or not isinstance(tv, int):
            raise InvalidUserToken("tv is not an integer")
        if int(claims["iat"]) > time.time() + IAT_LEEWAY_S:
            raise InvalidUserToken("iat is in the future")
        if not str(claims["jti"]):
            raise InvalidUserToken("empty jti")
        return UserClaims(UUID(str(claims["sub"])), int(claims["exp"]), tv, UUID(str(claims["fam"])))
    except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
        raise InvalidUserToken(str(exc)) from None
