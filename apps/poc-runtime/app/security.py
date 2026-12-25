"""CSP and security headers for apps/poc-runtime (POC-F06, module rule 11)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import Settings
from app.errors import REQUEST_ID_HEADER

VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def csp_header(settings: Settings) -> str:
    """Build the strict Content-Security-Policy header for every PoC runtime response."""
    hosts = " ".join(f"https://{h}" for h in settings.image_hosts)
    img_src = f"'self' {hosts} data:" if hosts else "'self' data:"
    ancestors = " ".join(o.strip() for o in re.split(r"[,\s]+", settings.web_origin) if o.strip()) or "'none'"
    return (
        "default-src 'self'; "
        "connect-src 'self'; "
        "form-action 'self'; "
        f"img-src {img_src}; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; "
        f"frame-ancestors {ancestors}"
    )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach request ID and mandatory PoC security headers on every response (never CORS)."""

    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._settings = settings
        self._csp = csp_header(settings)

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_rid = request.headers.get(REQUEST_ID_HEADER, "").strip()
        rid = incoming_rid if VALID_REQUEST_ID.fullmatch(incoming_rid) else str(uuid.uuid4())
        request.state.request_id = rid

        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        response.headers["Content-Security-Policy"] = self._csp
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if "Access-Control-Allow-Origin" in response.headers:
            del response.headers["Access-Control-Allow-Origin"]
        return response
