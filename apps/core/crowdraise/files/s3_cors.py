"""Bucket CORS so browsers can upload with a presigned POST and read with a presigned GET (PLAT-DELTA-01 D3)."""

from typing import Any

from botocore.exceptions import ClientError
from django.conf import settings

from crowdraise.files import s3


def cors_configuration() -> dict[str, Any]:
    """The same document for MinIO-compatible servers and AWS S3: origins come from `CORS_ALLOWED_ORIGINS`."""
    origins = [str(origin) for origin in settings.CORS_ALLOWED_ORIGINS]
    return {
        "CORSRules": [
            {
                "AllowedOrigins": origins,
                "AllowedMethods": ["GET", "HEAD", "POST", "PUT"],
                "AllowedHeaders": ["*"],
                "ExposeHeaders": ["ETag"],
                "MaxAgeSeconds": 600,
            }
        ]
    }


def apply() -> str:
    """Put the CORS document on the bucket (idempotent). Returns `applied`, or `unsupported` when the server has no
    bucket-CORS API (MinIO: its origins come from `MINIO_API_CORS_ALLOW_ORIGIN`, set in infra/docker-compose.yml)."""
    if not settings.CORS_ALLOWED_ORIGINS:
        raise ValueError("CORS_ALLOWED_ORIGINS is empty; there is nothing to allow.")
    try:
        s3._client().put_bucket_cors(Bucket=s3.bucket(), CORSConfiguration=cors_configuration())
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"NotImplemented", "MethodNotAllowed", "XNotImplemented"}:
            return "unsupported"
        raise
    return "applied"
