"""Authentication for `/internal/...` endpoints: service JWTs from the real-time gateway and the AI service."""

from django.contrib.auth.models import AnonymousUser
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView

from crowdraise.platform import service_jwt
from crowdraise.platform.service_jwt import Claims

AUDIENCE = "core"
ALLOWED_ISSUERS = {"realtime", "ai"}


class ServiceJWTAuthentication(BaseAuthentication):
    """`Authorization: Bearer <service jwt>` with aud `core`. Sets `request.service` and an anonymous `request.user`.

    A request without the header is left unauthenticated (`IsService` then answers 401); a bad token is 401 straight
    away, with no hint of which check failed.
    """

    def authenticate(self, request: Request) -> tuple[AnonymousUser, Claims] | None:
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        try:
            claims = service_jwt.verify(token.strip(), AUDIENCE, ALLOWED_ISSUERS)
        except service_jwt.InvalidServiceToken:
            raise AuthenticationFailed("Authentication required.") from None
        request.service = claims  # type: ignore[attr-defined]
        return AnonymousUser(), claims

    def authenticate_header(self, request: Request) -> str:
        return "Bearer"


class IsService(BasePermission):
    """Only requests authenticated by `ServiceJWTAuthentication`. Every `/internal/...` view uses both classes."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not isinstance(request.auth, Claims):
            raise NotAuthenticated()
        return True
