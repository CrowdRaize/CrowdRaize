"""Draft preview S3 storage, signed preview links, and 24-hour preview sweep (POC-F06)."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from django.conf import settings
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.files import s3
from crowdraise.platform.errors import DomainError
from crowdraise.poc import access, versions
from crowdraise.poc.models import PocSite

PREVIEW_AUDIENCE = "poc-preview"
MAX_PREVIEW_TTL_S = 600


def preview_s3_key(poc_id: str, ref: str) -> str:
    return f"poc-previews/{poc_id}/{ref}.json"


def create(poc: PocSite, spec_data: dict[str, Any], ref: str) -> None:
    """Write a draft preview spec object to S3 (`poc-previews/{poc_id}/{ref}.json`)."""
    payload = {
        "poc_id": poc.poc_id,
        "ref": ref,
        "spec": spec_data,
        "created_at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    s3.put(preview_s3_key(poc.poc_id, ref), raw, "application/json")


def link(poc: PocSite, user: User, ref: str) -> dict[str, str]:
    """Mint a short-lived HS256 preview JWT and return `{url, expires_at}`."""
    ttl = max(1, min(int(settings.POC_PREVIEW_TTL_S), MAX_PREVIEW_TTL_S))
    now = int(time.time())
    exp = now + ttl
    claims = {
        "poc": poc.poc_id,
        "ref": ref,
        "sub": str(user.pk),
        "iat": now,
        "exp": exp,
        "aud": PREVIEW_AUDIENCE,
    }
    token = jwt.encode(claims, settings.POC_PREVIEW_SIGNING_KEY, algorithm="HS256")
    expires_at = datetime.fromtimestamp(exp, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "url": f"{poc.public_url}?preview_token={token}",
        "expires_at": expires_at,
    }


def create_preview_link(
    user: User,
    poc_id: str,
    *,
    version: int | None = None,
    preview_id: UUID | None = None,
) -> dict[str, str]:
    """Issue a signed draft preview link for a version or chat-edit preview (team members only)."""
    poc = access.get_poc_for_team(user, poc_id)
    if version is not None:
        ver = versions.get(poc, version)
        ref = f"v{ver.version}"
        create(poc, ver.spec, ref)
        return link(poc, user, ref)

    if preview_id is not None:
        if hasattr(poc, "chat_edits"):
            edit = poc.chat_edits.filter(pk=preview_id, status="previewed").first()
            if edit is not None:
                return link(poc, user, f"c{edit.pk.hex}")
        raise DomainError("not_found", "Not found.", 404)

    raise DomainError(
        "validation_error",
        "Invalid input.",
        400,
        {"fields": {"non_field_errors": ["Provide either version or preview_id."]}},
    )


def sweep_old_previews(max_age_hours: int = 24) -> int:
    """Delete `poc-previews/` S3 objects older than `max_age_hours`."""
    client = s3._client()
    bucket_name = s3.bucket()
    cutoff = timezone.now() - timedelta(hours=max_age_hours)
    deleted = 0
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket_name, Prefix="poc-previews/"):
        for obj in page.get("Contents", []):
            key = obj.get("Key")
            last_mod = obj.get("LastModified")
            if isinstance(key, str) and last_mod is not None and last_mod < cutoff:
                s3.delete(key)
                deleted += 1
    return deleted
