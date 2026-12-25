"""DRF authentication for `Authorization: Bearer <access token>` (AUTH-F02)."""

from typing import Any
from uuid import UUID

import structlog
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from crowdraise.accounts.models import User
from crowdraise.auth import jwt
from crowdraise.auth.errors import TokenRevoked


class JWTAuthentication(BaseAuthentication):
    """Returns `(user, claims)`; `request.auth` is the claims dict (later features read `fam` from it).

    No header means anonymous (`None`). The user is loaded fresh on every request, so role and status are never taken
    from the token; a `tv` older than `user.token_version` is a revoked session.
    """

    keyword = "Bearer"

    def authenticate(self, request: Request) -> tuple[User, dict[str, Any]] | None:
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != self.keyword.lower():
            return None
        token = token.strip()
        if not token or " " in token:
            raise AuthenticationFailed(jwt.SIGN_IN_AGAIN)
        claims = jwt.decode_access(token)
        user = User.objects.select_related("admin_profile").filter(pk=UUID(claims["sub"])).first()
        if user is None:
            raise AuthenticationFailed(jwt.SIGN_IN_AGAIN)
        if claims["tv"] != user.token_version:
            raise TokenRevoked
        structlog.contextvars.bind_contextvars(user_id=str(user.pk))
        return user, claims

    def authenticate_header(self, request: Request) -> str:
        return self.keyword
