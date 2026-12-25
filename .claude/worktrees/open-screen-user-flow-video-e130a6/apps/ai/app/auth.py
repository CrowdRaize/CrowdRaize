"""Service-JWT authentication and the per-request context (spec §6.5)."""

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request

from app import service_jwt
from app.config import Settings
from app.errors import ApiError
from app.middleware import VALID_REQUEST_ID, set_request_id
from app.service_jwt import Claims

AUDIENCE = "ai"
ALLOWED_ISSUERS = {"core"}
SYSTEM_USER = "system"


@dataclass(frozen=True)
class RequestContext:
    user_id: str | None
    request_id: str
    task: str | None
    token_budget: int


def _unauthenticated() -> ApiError:
    return ApiError("unauthenticated", "Authentication required.", 401)


def require_service_jwt(request: Request) -> Claims:
    """The verified claims, or 401 `unauthenticated` (never saying which check failed)."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise _unauthenticated()
    try:
        claims = service_jwt.verify(token.strip(), AUDIENCE, ALLOWED_ISSUERS)
    except service_jwt.InvalidServiceToken:
        raise _unauthenticated() from None
    if not request.state.request_id_from_header and VALID_REQUEST_ID.fullmatch(claims.rid):
        set_request_id(request, claims.rid)
    request.state.claims = claims
    return claims


async def request_context(request: Request, claims: Annotated[Claims, Depends(require_service_jwt)]) -> RequestContext:
    settings: Settings = request.app.state.settings
    budget = settings.ai_default_token_budget
    if "json" in request.headers.get("content-type", ""):
        try:
            body: Any = await request.json()
        except ValueError:
            body = None
        value = body.get("token_budget") if isinstance(body, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            budget = value
    return RequestContext(
        user_id=None if claims.sub == SYSTEM_USER else claims.sub,
        request_id=request.state.request_id,
        task=claims.task,
        token_budget=budget,
    )
