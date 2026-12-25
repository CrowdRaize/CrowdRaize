"""Per-visitor Redis sandbox overlay, atomic flow state, and view/rate counters (POC-F06)."""

from __future__ import annotations

import copy
import json
import time
from typing import Any

from poc_spec import RecordNotFoundError

MAX_RECORD_BYTES = 8192
REC_PREFIX = "rec:"
FIELD_PERSONA = "__persona"
FIELD_VIEWED = "__viewed"
LASTVIEWED_HASH = "poc:lastviewed"


def snapshot_cache_key(poc_id: str) -> str:
    return f"poc:{poc_id}:snapshot"


def upgrade_cache_key(poc_id: str) -> str:
    return f"poc:{poc_id}:upgrade"


def visitor_hash_key(poc_id: str, sid: str, *, preview_ref: str | None = None) -> str:
    if preview_ref:
        return f"poc:{poc_id}:preview:{preview_ref}:visitor:{sid}"
    return f"poc:{poc_id}:visitor:{sid}"


def record_field(entity: str, record_id: str) -> str:
    return f"{REC_PREFIX}{entity}:{record_id}"


def merge_entity_records(
    sample_records: list[dict[str, Any]],
    overlay_hash: dict[str, str],
    entity: str,
) -> list[dict[str, Any]]:
    """Merge snapshot `sample_data[entity]` with visitor overlay (overlay wins by id; new appended)."""
    prefix = f"{REC_PREFIX}{entity}:"
    overlay_records: dict[str, dict[str, Any]] = {}
    for field_name, raw_json in overlay_hash.items():
        if field_name.startswith(prefix):
            rec_id = field_name[len(prefix) :]
            overlay_records[rec_id] = json.loads(raw_json)

    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for base_rec in sample_records:
        rid = str(base_rec.get("id", ""))
        seen_ids.add(rid)
        if rid in overlay_records:
            merged.append(copy.deepcopy(overlay_records[rid]))
        else:
            merged.append(copy.deepcopy(base_rec))

    # Append newly created visitor records in deterministic order by id.
    for rid in sorted(overlay_records):
        if rid not in seen_ids:
            merged.append(copy.deepcopy(overlay_records[rid]))
    return merged


def count_changed_records(overlay_hash: dict[str, str]) -> int:
    return sum(1 for k in overlay_hash if k.startswith(REC_PREFIX))


def serialized_record_bytes(record: dict[str, Any]) -> bytes:
    return json.dumps(record, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class SandboxFullError(Exception):
    """Raised when a visitor's overlay exceeds `POC_SANDBOX_MAX_CHANGES`."""


class RecordTooLargeError(Exception):
    """Raised when a single record exceeds 8 KB."""


class BufferedRedisSandboxState:
    """`SandboxState` backed by an initial Redis overlay hash that buffers mutations for atomic `MULTI` commit."""

    def __init__(
        self,
        sample_data: dict[str, list[dict[str, Any]]],
        overlay_hash: dict[str, str],
        *,
        max_changes: int,
    ) -> None:
        self._sample_data = sample_data
        self._overlay: dict[str, str] = dict(overlay_hash)
        self._pending_sets: dict[str, str] = {}
        self._max_changes = max_changes
        self._persona: str | None = overlay_hash.get(FIELD_PERSONA) or None
        self._counter = self._init_counter()

    def _init_counter(self) -> int:
        highest = 0
        for field_name in self._overlay:
            if field_name.startswith(REC_PREFIX):
                _, _, rid = field_name.partition(":")
                _, _, actual_id = rid.partition(":")
                if actual_id.startswith("u-"):
                    try:
                        highest = max(highest, int(actual_id[2:]))
                    except ValueError:
                        pass
        return highest

    @property
    def pending_sets(self) -> dict[str, str]:
        return dict(self._pending_sets)

    def get(self, entity: str) -> list[dict[str, Any]]:
        sample = self._sample_data.get(entity, [])
        return merge_entity_records(sample if isinstance(sample, list) else [], self._overlay, entity)

    def _next_id(self, entity: str) -> str:
        existing_ids = {str(r.get("id")) for r in self.get(entity)}
        while True:
            self._counter += 1
            candidate = f"u-{self._counter}"
            if candidate not in existing_ids:
                return candidate

    def _put_record(self, entity: str, record: dict[str, Any]) -> None:
        fkey = record_field(entity, str(record["id"]))
        if fkey not in self._overlay and count_changed_records(self._overlay) >= self._max_changes:
            raise SandboxFullError()
        encoded = serialized_record_bytes(record)
        if len(encoded) > MAX_RECORD_BYTES:
            raise RecordTooLargeError()
        text = encoded.decode("utf-8")
        self._overlay[fkey] = text
        self._pending_sets[fkey] = text

    def create(self, entity: str, values: dict[str, Any]) -> dict[str, Any]:
        rec = {"id": self._next_id(entity), **copy.deepcopy(values)}
        self._put_record(entity, rec)
        return copy.deepcopy(rec)

    def update(self, entity: str, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        records = self.get(entity)
        target = next((r for r in records if r.get("id") == record_id), None)
        if target is None:
            raise RecordNotFoundError(f"Record '{record_id}' not found in '{entity}'.")
        updated = copy.deepcopy(target)
        for k, v in values.items():
            if k != "id":
                updated[k] = copy.deepcopy(v)
        self._put_record(entity, updated)
        return copy.deepcopy(updated)

    @property
    def persona(self) -> str | None:
        return self._persona

    def set_persona(self, key: str) -> None:
        self._persona = key
        self._overlay[FIELD_PERSONA] = key
        self._pending_sets[FIELD_PERSONA] = key


async def record_view_if_due(redis_client: Any, poc_id: str, sid: str, ttl_s: int) -> None:
    """Count at most one view per visitor session per hour into `poc:lastviewed`."""
    now = int(time.time())
    vkey = visitor_hash_key(poc_id, sid)
    try:
        last_raw = await redis_client.hget(vkey, FIELD_VIEWED)
        if last_raw is not None:
            try:
                if now - int(last_raw) < 3600:
                    return
            except ValueError:
                pass
        pipe = redis_client.pipeline(transaction=True)
        pipe.hset(LASTVIEWED_HASH, poc_id, str(now))
        pipe.hset(vkey, FIELD_VIEWED, str(now))
        pipe.expire(vkey, ttl_s)
        await pipe.execute()
    except Exception:
        # Best-effort view counting must never break serving a published PoC.
        return
