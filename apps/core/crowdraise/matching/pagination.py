"""MATCH-F04 keyset cursor pagination."""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Q, QuerySet
from django.utils.dateparse import parse_datetime

from crowdraise.platform.errors import DomainError


def parse_cursor_datetime(raw: Any) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("Expected ISO datetime string")
    dt = parse_datetime(raw)
    if dt is None:
        raise ValueError("Invalid ISO datetime")
    return dt


def parse_cursor_uuid(raw: Any) -> UUID:
    if not isinstance(raw, str):
        raise ValueError("Expected UUID string")
    return UUID(raw)


def parse_cursor_int(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError("Expected int")
    return raw


class KeysetCursor:
    """Opaque base64url keyset cursor supporting configurable sort-key tuples."""

    @staticmethod
    def encode(values: Sequence[Any]) -> str:
        encoded_vals: list[Any] = []
        for v in values:
            if isinstance(v, datetime):
                encoded_vals.append(v.isoformat())
            elif isinstance(v, UUID):
                encoded_vals.append(str(v))
            else:
                encoded_vals.append(v)
        raw = json.dumps(encoded_vals, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def decode(cursor: str, *, expected_len: int) -> list[Any]:
        if not isinstance(cursor, str) or not cursor:
            raise DomainError("invalid_cursor", "Invalid cursor.", 400)
        padded = cursor + "=" * (-len(cursor) % 4)
        try:
            raw = base64.urlsafe_b64decode(padded.encode("ascii"))
            data = json.loads(raw.decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise DomainError("invalid_cursor", "Invalid cursor.", 400) from None
        if not isinstance(data, list) or len(data) != expected_len:
            raise DomainError("invalid_cursor", "Invalid cursor.", 400)
        return data

    @classmethod
    def apply(
        cls,
        qs: QuerySet[Any],
        cursor: str | None,
        key_specs: Sequence[tuple[str, bool, Callable[[Any], Any]]],
    ) -> QuerySet[Any]:
        if not cursor:
            return qs
        raw_vals = cls.decode(cursor, expected_len=len(key_specs))
        parsed_vals: list[Any] = []
        for raw_val, (_, _, parser) in zip(raw_vals, key_specs, strict=True):
            try:
                parsed_vals.append(parser(raw_val))
            except (ValueError, TypeError):
                raise DomainError("invalid_cursor", "Invalid cursor.", 400) from None

        combined = Q()
        for i, (field, descending, _) in enumerate(key_specs):
            eq_kwargs = {key_specs[j][0]: parsed_vals[j] for j in range(i)}
            op = "lt" if descending else "gt"
            branch = Q(**eq_kwargs, **{f"{field}__{op}": parsed_vals[i]})
            combined |= branch
        return qs.filter(combined)
