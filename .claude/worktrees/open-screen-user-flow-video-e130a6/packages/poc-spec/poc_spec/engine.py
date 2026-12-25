"""Shared pure-Python PoC flow engine and sandbox record validation (POC-F06, POC-D1)."""

from __future__ import annotations

import copy
import datetime
import math
import re
from dataclasses import dataclass
from typing import Any, Protocol

from poc_spec.jsonlogic import MAX_EVAL_OPS, EngineError, OpBudget, evaluate

MAX_FLOW_STEPS = 20
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DANGEROUS_SCHEME_RE = re.compile(r"(?:javascript|data|vbscript)\s*:", re.IGNORECASE)


class FlowNotFoundError(Exception):
    """Raised when a flow key does not exist in the PoC spec."""


class RecordNotFoundError(Exception):
    """Raised when an update targets a non-existent record."""


class SandboxState(Protocol):
    """Protocol implemented by both `InMemoryState` (checker/tests) and Redis sandbox (runtime)."""

    def get(self, entity: str) -> list[dict[str, Any]]: ...

    def create(self, entity: str, values: dict[str, Any]) -> dict[str, Any]: ...

    def update(self, entity: str, record_id: str, values: dict[str, Any]) -> dict[str, Any]: ...

    @property
    def persona(self) -> str | None: ...

    def set_persona(self, key: str) -> None: ...


class InMemoryState:
    """In-memory `SandboxState` over a deep copy of `sample_data` (used by POC-F15 checker and tests)."""

    def __init__(self, sample_data: dict[str, list[dict[str, Any]]], *, persona: str | None = None) -> None:
        self._data: dict[str, list[dict[str, Any]]] = {
            k: copy.deepcopy(v) for k, v in sample_data.items() if isinstance(v, list)
        }
        self._persona: str | None = persona
        self._counter = 0

    def get(self, entity: str) -> list[dict[str, Any]]:
        return [copy.deepcopy(r) for r in self._data.get(entity, [])]

    def _next_id(self, entity: str) -> str:
        existing_ids = {str(r.get("id")) for r in self._data.get(entity, [])}
        while True:
            self._counter += 1
            candidate = f"u-{self._counter}"
            if candidate not in existing_ids:
                return candidate

    def create(self, entity: str, values: dict[str, Any]) -> dict[str, Any]:
        rec = {"id": self._next_id(entity), **copy.deepcopy(values)}
        self._data.setdefault(entity, []).append(rec)
        return copy.deepcopy(rec)

    def update(self, entity: str, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        records = self._data.get(entity, [])
        for rec in records:
            if rec.get("id") == record_id:
                for k, v in values.items():
                    if k != "id":
                        rec[k] = copy.deepcopy(v)
                return copy.deepcopy(rec)
        raise RecordNotFoundError(f"Record '{record_id}' not found in '{entity}'.")

    @property
    def persona(self) -> str | None:
        return self._persona

    def set_persona(self, key: str) -> None:
        self._persona = key


@dataclass(frozen=True)
class FlowResult:
    ok: bool
    effects: list[dict[str, Any]]
    error: dict[str, Any] | None = None


def _is_valid_date(val: str) -> bool:
    if not _DATE_RE.match(val):
        return False
    try:
        datetime.date.fromisoformat(val)
    except ValueError:
        return False
    return True


def _coerce_field_value(
    field: dict[str, Any],
    value: Any,
    *,
    existing_records_by_entity: dict[str, list[dict[str, Any]]],
) -> tuple[Any, str | None]:
    ftype = field.get("type")
    if value is None:
        if field.get("required"):
            return None, "This field is required."
        return None, None

    if ftype in ("text", "long_text", "image"):
        if not isinstance(value, str):
            return None, f"Expected string for {ftype} field."
        if len(value) > 2000:
            return None, "String exceeds maximum length of 2000 characters."
        if "<" in value or ">" in value or _DANGEROUS_SCHEME_RE.search(value):
            return None, "String contains disallowed characters or URI scheme."
        return value, None

    if ftype in ("number", "money"):
        if isinstance(value, bool):
            return None, f"Expected number for {ftype} field."
        if isinstance(value, (int, float)):
            if math.isnan(value) or math.isinf(value):
                return None, "Number must be finite."
            return value, None
        if isinstance(value, str):
            stripped = value.strip()
            try:
                num = float(stripped)
            except ValueError:
                return None, f"Expected number for {ftype} field."
            if math.isnan(num) or math.isinf(num):
                return None, "Number must be finite."
            return int(num) if num.is_integer() and "." not in stripped else num, None
        return None, f"Expected number for {ftype} field."

    if ftype == "boolean":
        if isinstance(value, bool):
            return value, None
        if isinstance(value, str):
            low = value.strip().lower()
            if low == "true":
                return True, None
            if low == "false":
                return False, None
        return None, "Expected boolean value."

    if ftype == "date":
        if not isinstance(value, str) or not _is_valid_date(value):
            return None, "Expected YYYY-MM-DD date string."
        return value, None

    if ftype == "enum":
        options = field.get("options") or []
        if not isinstance(value, str) or value not in options:
            return None, "Value must be one of the declared enum options."
        return value, None

    if ftype == "reference":
        if not isinstance(value, str) or not value:
            return None, "Expected reference record id."
        ref_entity = str(field.get("ref_entity", ""))
        valid_ids = {str(r.get("id")) for r in existing_records_by_entity.get(ref_entity, [])}
        if value not in valid_ids:
            return None, f"Referenced record '{value}' does not exist in '{ref_entity}'."
        return value, None

    return value, None


def coerce_and_validate_record(
    entity_def: dict[str, Any],
    values: dict[str, Any],
    *,
    existing_records_by_entity: dict[str, list[dict[str, Any]]],
    partial: bool = False,
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Validate and coerce record fields against an entity definition.

    Returns `(coerced_values, field_errors)`.
    """
    fields_map: dict[str, dict[str, Any]] = {
        str(f["key"]): f for f in entity_def.get("fields", []) if isinstance(f, dict) and "key" in f
    }
    coerced: dict[str, Any] = {}
    errors: dict[str, list[str]] = {}

    for k, v in values.items():
        if k == "id":
            continue
        if k not in fields_map:
            errors.setdefault(k, []).append("Unknown field.")
            continue
        val, err = _coerce_field_value(fields_map[k], v, existing_records_by_entity=existing_records_by_entity)
        if err is not None:
            errors.setdefault(k, []).append(err)
        else:
            coerced[k] = val

    if not partial:
        for fkey, fdef in fields_map.items():
            if fdef.get("required") and fkey not in coerced and fkey not in errors:
                errors.setdefault(fkey, []).append("This field is required.")

    return coerced, errors


def _eval_step_value(raw: Any, data: dict[str, Any], budget: OpBudget) -> Any:
    if isinstance(raw, dict) and "expr" in raw:
        return evaluate(raw["expr"], data, budget=budget)
    return raw


def _snapshot_records_by_entity(spec: dict[str, Any], state: SandboxState) -> dict[str, list[dict[str, Any]]]:
    return {
        str(e["key"]): state.get(str(e["key"])) for e in spec.get("entities", []) if isinstance(e, dict) and "key" in e
    }


def run_flow(
    spec: dict[str, Any],
    flow_key: str,
    state: SandboxState,
    *,
    inputs: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> FlowResult:
    """Execute a declared flow deterministically against `state`."""
    flows = spec.get("flows") or []
    flow = next((f for f in flows if isinstance(f, dict) and f.get("key") == flow_key), None)
    if flow is None:
        raise FlowNotFoundError(f"Flow '{flow_key}' not found.")

    steps = flow.get("steps") or []
    if len(steps) > MAX_FLOW_STEPS:
        return FlowResult(ok=False, effects=[], error={"step": MAX_FLOW_STEPS, "reason": "too_many_steps"})

    entities_by_key = {str(e["key"]): e for e in spec.get("entities", []) if isinstance(e, dict) and "key" in e}
    pages_by_key = {str(p["key"]): p for p in spec.get("pages", []) if isinstance(p, dict) and "key" in p}
    personas_by_key = {str(p["key"]): p for p in spec.get("personas", []) if isinstance(p, dict) and "key" in p}

    safe_inputs = copy.deepcopy(inputs) if isinstance(inputs, dict) else {}
    safe_context = copy.deepcopy(context) if isinstance(context, dict) else {}

    # Resolve context record when `context.record_id` is supplied.
    context_record: dict[str, Any] | None = None
    ctx_rid = safe_context.get("record_id")
    if isinstance(ctx_rid, str) and ctx_rid:
        trigger_page_key = (flow.get("trigger") or {}).get("page")
        trigger_page = pages_by_key.get(str(trigger_page_key)) if trigger_page_key else None
        trigger_entity = trigger_page.get("entity") if isinstance(trigger_page, dict) else None
        search_entities = [trigger_entity] if isinstance(trigger_entity, str) else list(entities_by_key)
        for ent_key in search_entities:
            for rec in state.get(ent_key):
                if rec.get("id") == ctx_rid:
                    context_record = rec
                    break
            if context_record is not None:
                break

    vars_map: dict[str, Any] = {}
    current_persona_obj = personas_by_key.get(state.persona) if state.persona else None
    data: dict[str, Any] = {
        "inputs": safe_inputs,
        "context": safe_context,
        "persona": current_persona_obj,
        "vars": vars_map,
        "record": context_record,
    }
    budget = OpBudget(remaining=MAX_EVAL_OPS)
    effects: list[dict[str, Any]] = []

    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "invalid_step"})
        stype = step.get("type")
        try:
            if stype == "compute":
                assign_to = str(step.get("assign_to", ""))
                vars_map[assign_to] = evaluate(step.get("expr"), data, budget=budget)

            elif stype == "create_record":
                ent_key = str(step.get("entity", ""))
                ent_def = entities_by_key.get(ent_key)
                if ent_def is None:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "unknown_entity"})
                raw_values = step.get("values") or {}
                eval_values = {k: _eval_step_value(v, data, budget) for k, v in raw_values.items()}
                existing_by_entity = _snapshot_records_by_entity(spec, state)
                coerced, field_errors = coerce_and_validate_record(
                    ent_def,
                    eval_values,
                    existing_records_by_entity=existing_by_entity,
                    partial=False,
                )
                if field_errors:
                    return FlowResult(
                        ok=False,
                        effects=[],
                        error={"step": idx, "reason": "validation_error", "fields": field_errors},
                    )
                created = state.create(ent_key, coerced)
                effects.append({"type": "record_created", "entity": ent_key, "record": created})

            elif stype == "update_record":
                ent_key = str(step.get("entity", ""))
                ent_def = entities_by_key.get(ent_key)
                if ent_def is None:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "unknown_entity"})
                rec_selector = step.get("record") or {}
                target_id: Any = None
                if "id" in rec_selector:
                    target_id = rec_selector["id"]
                elif rec_selector.get("from") == "input":
                    target_id = safe_inputs.get("record_id")
                elif rec_selector.get("from") == "context":
                    target_id = safe_context.get("record_id")
                if not isinstance(target_id, str) or not target_id:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "record_not_found"})

                raw_values = step.get("values") or {}
                eval_values = {k: _eval_step_value(v, data, budget) for k, v in raw_values.items()}
                existing_by_entity = _snapshot_records_by_entity(spec, state)
                coerced, field_errors = coerce_and_validate_record(
                    ent_def,
                    eval_values,
                    existing_records_by_entity=existing_by_entity,
                    partial=True,
                )
                if field_errors:
                    return FlowResult(
                        ok=False,
                        effects=[],
                        error={"step": idx, "reason": "validation_error", "fields": field_errors},
                    )
                try:
                    updated = state.update(ent_key, target_id, coerced)
                except RecordNotFoundError:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "record_not_found"})
                effects.append({"type": "record_updated", "entity": ent_key, "record": updated})

            elif stype == "navigate":
                page_key = str(step.get("page", ""))
                if page_key not in pages_by_key:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "unknown_page"})
                effects.append({"type": "navigate", "page": page_key})

            elif stype == "show_toast":
                effects.append(
                    {
                        "type": "toast",
                        "level": str(step.get("level", "info")),
                        "message": str(step.get("message", "")),
                    }
                )

            elif stype == "simulate_payment":
                raw_amt = _eval_step_value(step.get("amount"), data, budget)
                if isinstance(raw_amt, bool) or not isinstance(raw_amt, (int, float)):
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "invalid_amount"})
                if math.isnan(raw_amt) or math.isinf(raw_amt) or raw_amt < 0:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "invalid_amount"})
                effects.append(
                    {
                        "type": "payment_simulated",
                        "amount": raw_amt,
                        "currency": str(spec.get("currency", "USD")),
                        "label": str(step.get("label", "")),
                    }
                )

            elif stype == "simulate_login":
                pkey = str(step.get("persona", ""))
                if pkey not in personas_by_key:
                    return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "unknown_persona"})
                state.set_persona(pkey)
                data["persona"] = personas_by_key[pkey]
                effects.append({"type": "persona_changed", "persona": pkey})

            else:
                return FlowResult(ok=False, effects=[], error={"step": idx, "reason": "unknown_step_type"})

        except EngineError as exc:
            return FlowResult(ok=False, effects=[], error={"step": idx, "reason": exc.code})

    return FlowResult(ok=True, effects=effects, error=None)
