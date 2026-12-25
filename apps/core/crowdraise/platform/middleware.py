"""Request id propagation, access logging and the last-resort JSON error for /api/ paths."""

import re
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import structlog
from django.http import Http404, HttpRequest, HttpResponse

REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-_.]{8,128}$")
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

access_logger = structlog.get_logger("crowdraise.access")
error_logger = structlog.get_logger("crowdraise.errors")


def current_request_id() -> str | None:
    """The id of the request being handled in this context, or None outside a request."""
    return _request_id.get()


@contextmanager
def request_id_context(request_id: str | None) -> Iterator[None]:
    """Run a block (for example an event handler in a worker) as part of the request that caused it."""
    token = _request_id.set(request_id or None)
    structlog.contextvars.bind_contextvars(request_id=request_id or None)
    try:
        yield
    finally:
        structlog.contextvars.unbind_contextvars("request_id")
        _request_id.reset(token)


def _resolve_request_id(incoming: str | None) -> str:
    if incoming and _VALID_REQUEST_ID.fullmatch(incoming):
        return incoming
    return str(uuid.uuid4())


class RequestIdMiddleware:
    """Accepts a valid incoming X-Request-ID or generates a UUID4, binds it to every log line, echoes it back,
    and writes one access log line per request."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request_id = _resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        token = _request_id.set(request_id)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id, user_id=None, path=request.path, method=request.method
        )
        started = time.perf_counter()
        try:
            response = self.get_response(request)
            response[REQUEST_ID_HEADER] = request_id
            access_logger.info(
                "request",
                status=response.status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return response
        finally:
            structlog.contextvars.clear_contextvars()
            _request_id.reset(token)


class ApiExceptionMiddleware:
    """Turns any exception that escapes a non-DRF view under /api/ into the JSON error envelope, so no stack trace
    reaches an API client even with DEBUG on."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        return self.get_response(request)

    def process_exception(self, request: HttpRequest, exception: Exception) -> HttpResponse | None:
        # Imported here: crowdraise.platform.exceptions imports this module (current_request_id).
        from crowdraise.platform.exceptions import internal_error_response, is_api_path, not_found_response

        if not is_api_path(request):
            return None
        if isinstance(exception, Http404):
            return not_found_response()
        error_logger.error("unhandled_exception", exc_info=exception)
        return internal_error_response()
