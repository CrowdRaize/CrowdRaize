"""Request id propagation and one access log line per request."""

import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.errors import REQUEST_ID_HEADER

VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-_.]{8,128}$")
access_logger = structlog.get_logger("ai.access")


def set_request_id(request: Request, request_id: str) -> None:
    request.state.request_id = request_id
    structlog.contextvars.bind_contextvars(request_id=request_id)


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Uses a valid incoming `X-Request-ID`, else a new UUID4. Once a token is verified, `auth` replaces a generated
    id with the token's `rid` claim, so a call from Core keeps Core's request id. The final id is echoed back."""

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER)
        request.state.request_id_from_header = bool(incoming and VALID_REQUEST_ID.fullmatch(incoming))
        structlog.contextvars.clear_contextvars()
        set_request_id(request, incoming if incoming and VALID_REQUEST_ID.fullmatch(incoming) else str(uuid.uuid4()))
        structlog.contextvars.bind_contextvars(path=request.url.path, method=request.method)
        started = time.perf_counter()
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request.state.request_id
        access_logger.info(
            "request", status=response.status_code, duration_ms=round((time.perf_counter() - started) * 1000, 2)
        )
        structlog.contextvars.clear_contextvars()
        return response
