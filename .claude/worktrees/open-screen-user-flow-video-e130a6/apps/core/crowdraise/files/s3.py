"""Thin boto3 wrapper: presigned POST/GET, head, ranged read, streaming read, put and delete."""

import hashlib
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError
from django.conf import settings

PRESIGN_EXPIRY_SECONDS = 300
CHUNK = 1_048_576
_clients: dict[tuple[str, ...], Any] = {}


def _client(public: bool = False) -> Any:
    endpoint = (settings.S3_PUBLIC_ENDPOINT_URL if public else "") or settings.S3_ENDPOINT_URL
    cache_key = (endpoint, settings.S3_ACCESS_KEY, settings.S3_SECRET_KEY, settings.S3_REGION)
    if cache_key not in _clients:
        _clients[cache_key] = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            aws_access_key_id=settings.S3_ACCESS_KEY or None,
            aws_secret_access_key=settings.S3_SECRET_KEY or None,
            region_name=settings.S3_REGION,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=5,
                read_timeout=30,
                retries={"max_attempts": 3},
            ),
        )
    return _clients[cache_key]


def bucket() -> str:
    return str(settings.S3_BUCKET)


def presign_post(key: str, content_type: str, max_bytes: int) -> dict[str, Any]:
    """Presigned POST: exact key, exact Content-Type, 1..max_bytes, valid for 300 s."""
    return dict(
        _client(public=True).generate_presigned_post(
            bucket(),
            key,
            Fields={"Content-Type": content_type},
            Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, max_bytes]],
            ExpiresIn=PRESIGN_EXPIRY_SECONDS,
        )
    )


def presign_get(key: str, filename: str) -> str:
    safe = filename.replace('"', "'")
    return str(
        _client(public=True).generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket(),
                "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{safe}"',
            },
            ExpiresIn=PRESIGN_EXPIRY_SECONDS,
        )
    )


def head_size(key: str) -> int | None:
    """Object size in bytes, or None when the object does not exist."""
    try:
        return int(_client().head_object(Bucket=bucket(), Key=key)["ContentLength"])
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            return None
        raise


def read_head(key: str, nbytes: int = 8192) -> bytes:
    body = _client().get_object(Bucket=bucket(), Key=key, Range=f"bytes=0-{nbytes - 1}")["Body"]
    try:
        return bytes(body.read())
    finally:
        body.close()


def open_stream(key: str) -> Any:
    """A file-like body (`read(n)`, `close()`) streamed from S3; the caller closes it."""
    return _client().get_object(Bucket=bucket(), Key=key)["Body"]


def iter_chunks(key: str) -> Iterator[bytes]:
    body = open_stream(key)
    try:
        while chunk := body.read(CHUNK):
            yield bytes(chunk)
    finally:
        body.close()


def sha256_of(key: str) -> str:
    digest = hashlib.sha256()
    for chunk in iter_chunks(key):
        digest.update(chunk)
    return digest.hexdigest()


def put(key: str, data: bytes, content_type: str) -> None:
    extra: dict[str, Any] = {}
    if settings.S3_SSE:
        extra["ServerSideEncryption"] = settings.S3_SSE
    _client().put_object(Bucket=bucket(), Key=key, Body=data, ContentType=content_type, **extra)


def delete(key: str) -> None:
    _client().delete_object(Bucket=bucket(), Key=key)


def expiry_delta() -> timedelta:
    return timedelta(seconds=PRESIGN_EXPIRY_SECONDS)
