"""`@idempotent()`: make a mutating DRF view safe to retry (PLAT-F05).

The first request with a given `Idempotency-Key` claims a row (`in_progress`), runs the view and stores the response
(`completed`). Duplicates replay the stored response without running the view. The claim and the completion are two
short transactions, so the view may use its own transactions and call providers.
"""

import functools
import hashlib
import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any, TypeVar, cast

from django.db import IntegrityError, transaction
from django.http import HttpResponseBase, QueryDict
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response

from crowdraise.platform.canonical import canonical_json
from crowdraise.platform.errors import DomainError
from crowdraise.platform.exceptions import api_exception_handler, envelope
from crowdraise.platform.models import IdempotencyRecord

HEADER = "Idempotency-Key"
KEY_PATTERN = r"^[A-Za-z0-9_\-:.]+$"
KEY_MAX_LENGTH = 255
TTL = timedelta(hours=24)
REPLAY_HEADER = "Idempotent-Replayed"
_STORED_HEADERS = ("Content-Type", "Location")
_CLAIM_ATTEMPTS = 3

F = TypeVar("F", bound=Callable[..., Any])


def _body_fingerprint(request: Request) -> Any:
    data = request.data
    files = request.FILES
    if not isinstance(data, QueryDict):
        return data
    fields = {name: data.getlist(name) for name in sorted(data.keys()) if name not in files}
    digests: dict[str, list[str]] = {}
    for name in sorted(files.keys()):
        digests[name] = []
        for uploaded in files.getlist(name):
            sha = hashlib.sha256()
            for chunk in uploaded.chunks():
                sha.update(chunk)
            digests[name].append(sha.hexdigest())
    return {"fields": fields, "files": digests}


def request_hash(request: Request) -> str:
    """SHA-256 of `METHOD \\n path \\n canonical body`. Multipart: sorted non-file fields plus each file's SHA-256."""
    text = f"{request.method}\n{request.path}\n{canonical_json(_body_fingerprint(request))}"
    return hashlib.sha256(text.encode()).hexdigest()


def _read_key(request: Request, required: bool) -> str | None:
    key = request.headers.get(HEADER)
    if key is None:
        if required:
            raise DomainError("idempotency_key_required", f"The {HEADER} header is required.", 400)
        return None
    if not 1 <= len(key) <= KEY_MAX_LENGTH or not re.fullmatch(KEY_PATTERN, key):
        raise ValidationError({HEADER: [f"Must be 1-{KEY_MAX_LENGTH} characters: letters, digits, _ - : ."]})
    return key


def _scope(request: Request) -> tuple[str, Any]:
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return f"user:{user.pk}", user
    return f"ip:{request.META.get('REMOTE_ADDR', 'unknown')}", None


def _claim(
    request: Request, scope: str, user: Any, key: str, digest: str
) -> tuple[IdempotencyRecord | None, IdempotencyRecord | None]:
    """Return (claimed, existing): our new `in_progress` row, or the live row that blocks it.

    An expired row is deleted and replaced in the same transaction. If the claim keeps losing a race, the last
    row seen is returned as `existing`; if it vanished, `existing` is None and the caller reports in progress.
    """
    existing: IdempotencyRecord | None = None
    for _ in range(_CLAIM_ATTEMPTS):
        now = timezone.now()
        with transaction.atomic():
            record = IdempotencyRecord(
                user=user,
                scope=scope,
                key=key,
                method=request.method or "",
                path=request.path[:512],
                request_hash=digest,
                expires_at=now + TTL,
            )
            try:
                with transaction.atomic():  # savepoint: a unique violation must not poison the outer transaction
                    record.save(force_insert=True)
                return record, None
            except IntegrityError:
                pass
            existing = IdempotencyRecord.objects.filter(scope=scope, key=key).first()
            if existing is None:  # deleted between our insert and read (a 5xx cleanup); try again
                continue
            if existing.expires_at > now:
                return None, existing
            IdempotencyRecord.objects.filter(pk=existing.pk, expires_at__lte=now).delete()
    return None, existing


def _json_safe(data: Any) -> Any:
    """What the client would receive as JSON, as plain Python (UUIDs, Decimals, datetimes become strings)."""
    if data is None:
        return None
    return json.loads(JSONRenderer().render(data))


def _store(record: IdempotencyRecord, response: HttpResponseBase) -> None:
    if isinstance(response, Response):
        body = _json_safe(response.data)
    else:
        raw = response.content if hasattr(response, "content") else b""
        body = json.loads(raw) if raw else None
    if isinstance(response, Response) and not response.is_rendered:
        # Not rendered yet, so the Content-Type header is still Django's default; the renderer decides it later.
        renderer = getattr(response, "accepted_renderer", None)
        headers = {"Content-Type": getattr(renderer, "media_type", "application/json")}
        if response.has_header("Location"):
            headers["Location"] = response["Location"]
    else:
        headers = {name: response[name] for name in _STORED_HEADERS if response.has_header(name)}
    IdempotencyRecord.objects.filter(pk=record.pk).update(
        state=IdempotencyRecord.State.COMPLETED,
        response_status=response.status_code,
        response_body=body,
        response_headers=headers,
        updated_at=timezone.now(),
    )


def _release(record: IdempotencyRecord) -> None:
    IdempotencyRecord.objects.filter(pk=record.pk).delete()


def _replay(existing: IdempotencyRecord) -> Response:
    headers = {k: v for k, v in existing.response_headers.items() if k != "Content-Type"}
    headers[REPLAY_HEADER] = "true"
    return Response(
        existing.response_body,
        status=existing.response_status,
        headers=headers,
    )


def idempotent(required: bool = True) -> Callable[[F], F]:
    """Decorate a DRF view method (`post`, or a `ViewSet` action under `@action`). See the module docstring."""

    def decorator(view_method: F) -> F:
        @functools.wraps(view_method)
        def wrapper(self: Any, request: Request, *args: Any, **kwargs: Any) -> Any:
            key = _read_key(request, required)
            if key is None:
                return view_method(self, request, *args, **kwargs)
            scope, user = _scope(request)
            digest = request_hash(request)
            claimed, existing = _claim(request, scope, user, key, digest)
            if claimed is None:
                if existing is not None and existing.request_hash != digest:
                    raise DomainError(
                        "idempotency_key_mismatch", f"This {HEADER} was already used with a different request.", 422
                    )
                if existing is not None and existing.state == IdempotencyRecord.State.COMPLETED:
                    return _replay(existing)
                return Response(
                    envelope(
                        "idempotency_in_progress",
                        "A request with this key is still being processed.",
                        {"retry_after": 1},
                    ),
                    status=409,
                    headers={"Retry-After": "1"},
                )
            try:
                response = view_method(self, request, *args, **kwargs)
            except Exception as exc:
                handled = api_exception_handler(exc, {})
                if handled.status_code >= 500:
                    _release(claimed)
                    raise
                _store(claimed, handled)
                return handled
            except BaseException:
                _release(claimed)
                raise
            if response.status_code >= 500:
                _release(claimed)
            else:
                _store(claimed, response)
            return response

        schema = extend_schema(
            parameters=[
                OpenApiParameter(
                    name=HEADER,
                    type=OpenApiTypes.STR,
                    location=OpenApiParameter.HEADER,
                    required=required,
                    description="Unique key (1-255 chars: letters, digits, _ - : .). A retry with the same key and "
                    "request replays the first response (`Idempotent-Replayed: true`).",
                )
            ]
        )
        return cast(F, schema(wrapper))

    return decorator
