"""OpenAPI helper for the ONBD endpoints: error examples become declared error responses.

drf-spectacular drops an example whose status code is not a declared response, so `schema(...)` (a drop-in for
`extend_schema`) turns every response-only example with a 4xx/5xx status into an `ErrorEnvelope` response of that
status. Request examples and success examples are passed through unchanged."""

from collections.abc import Callable
from typing import Any, TypeVar

from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema

from crowdraise.auth.serializers import ErrorEnvelopeSerializer


def _error_status(example: OpenApiExample) -> int | None:
    for status in example.status_codes or []:
        if str(status).isdigit() and int(status) >= 400:
            return int(status)
    return None


_F = TypeVar("_F", bound=Callable[..., Any])


def schema(*, responses: Any = None, examples: list[OpenApiExample] | None = None, **kwargs: Any) -> Callable[[_F], _F]:
    kept: list[OpenApiExample] = []
    grouped: dict[int, list[OpenApiExample]] = {}
    for example in examples or []:
        status = _error_status(example)
        if status is None:
            kept.append(example)
        else:
            grouped.setdefault(status, []).append(example)
    declared: dict[Any, Any] = dict(responses) if isinstance(responses, dict) and responses else {200: responses}
    if responses is None:
        declared = {}
    for status, items in grouped.items():
        declared[status] = OpenApiResponse(response=ErrorEnvelopeSerializer, description="Error", examples=items)
    return extend_schema(responses=declared or None, examples=kept or None, **kwargs)
