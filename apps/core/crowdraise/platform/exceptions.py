"""The single API error envelope: {"error": {"code", "message", "details", "request_id"}}."""

import math
from typing import Any

import structlog
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import set_rollback

from crowdraise.platform.errors import DomainError
from crowdraise.platform.middleware import current_request_id

logger = structlog.get_logger(__name__)

INTERNAL_ERROR_MESSAGE = "An unexpected error occurred."
_DRF_AUTH_CODES = frozenset({"authentication_failed", "not_authenticated"})


def envelope(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details if details is not None else {},
            "request_id": current_request_id(),
        }
    }


def _validation_details(detail: Any) -> dict[str, Any]:
    if isinstance(detail, dict):
        return {"fields": detail}
    if isinstance(detail, list):
        return {"fields": {"non_field_errors": detail}}
    return {"fields": {"non_field_errors": [detail]}}


def _map(exc: Exception) -> tuple[int, str, str, dict[str, Any], dict[str, str]]:
    """Return (status, code, message, details, headers) for an exception, per the PLAT-F02 mapping table."""
    if isinstance(exc, DomainError):
        headers = (
            {"Retry-After": str(exc.details["retry_after"])}
            if exc.status == 429 and "retry_after" in exc.details
            else {}
        )
        return exc.status, exc.code, exc.message, exc.details, headers
    if isinstance(exc, drf.ValidationError):
        return 400, "validation_error", "Invalid input.", _validation_details(exc.detail), {}
    if isinstance(exc, drf.NotAuthenticated | drf.AuthenticationFailed):
        # DRF's own codes stay `unauthenticated`; an authentication class may raise a subclass with a code of its own
        # (`token_expired`, `token_revoked`). The view adds `auth_header` when its authenticator defines one.
        codes = exc.get_codes()
        code = codes if isinstance(codes, str) and codes not in _DRF_AUTH_CODES else "unauthenticated"
        auth_header = getattr(exc, "auth_header", None)
        return 401, code, str(exc.detail), {}, {"WWW-Authenticate": str(auth_header)} if auth_header else {}
    if isinstance(exc, drf.PermissionDenied | DjangoPermissionDenied):
        message = str(exc.detail) if isinstance(exc, drf.APIException) else "You do not have permission."
        return 403, "forbidden_role", message, {}, {}
    if isinstance(exc, drf.NotFound | Http404):
        return 404, "not_found", "Not found.", {}, {}
    if isinstance(exc, drf.MethodNotAllowed):
        return 405, "method_not_allowed", str(exc.detail), {}, {}
    if isinstance(exc, drf.UnsupportedMediaType):
        return 415, "unsupported_media_type", str(exc.detail), {}, {}
    if isinstance(exc, drf.ParseError):
        return 400, "malformed_json", str(exc.detail), {}, {}
    if isinstance(exc, drf.Throttled):
        # Throttled sets `wait` in __init__; the DRF stubs do not declare it.
        wait: float | None = getattr(exc, "wait", None)
        retry_after = math.ceil(wait) if wait is not None else 1
        return (
            429,
            "rate_limited",
            "Too many requests.",
            {"retry_after": retry_after},
            {"Retry-After": str(retry_after)},
        )
    if isinstance(exc, drf.APIException):
        # Any other DRF exception keeps its own status and default code.
        codes = exc.get_codes()
        code = codes if isinstance(codes, str) else "error"
        return exc.status_code, code, str(exc.detail), {}, {}
    return 500, "internal_error", INTERNAL_ERROR_MESSAGE, {}, {}


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """DRF EXCEPTION_HANDLER: every exception from a DRF view becomes the error envelope."""
    status, code, message, details, headers = _map(exc)
    if status >= 500:
        logger.error("unhandled_exception", exc_info=exc)
    set_rollback()
    return Response(envelope(code, message, details), status=status, headers=headers)


def internal_error_response() -> JsonResponse:
    return JsonResponse(envelope("internal_error", INTERNAL_ERROR_MESSAGE), status=500)


def not_found_response() -> JsonResponse:
    return JsonResponse(envelope("not_found", "Not found."), status=404)


def is_api_path(request: HttpRequest) -> bool:
    return request.path.startswith("/api/")
