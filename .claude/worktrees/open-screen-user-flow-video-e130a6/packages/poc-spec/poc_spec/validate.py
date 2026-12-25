"""PoC spec validator: JSON Schema (Draft 2020-12) + structural checks + safety checks."""

from __future__ import annotations

import datetime
import functools
import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from poc_spec import safety
from poc_spec.errors import SpecError, json_pointer

MAX_ERRORS = 50
MAX_TOTAL_SAMPLE_RECORDS = 1000

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "poc_spec.v1.json"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@functools.lru_cache(maxsize=1)
def load_schema() -> dict[str, Any]:
    """Load the canonical poc_spec.v1 JSON Schema."""
    data: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return data


@functools.lru_cache(maxsize=1)
def _get_validator() -> Draft202012Validator:
    return Draft202012Validator(load_schema())


def _is_valid_date_str(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _check_field_value_type(field: dict[str, Any], value: Any) -> str | None:
    """Return an error message if value does not match field type, else None."""
    ftype = field.get("type")
    if value is None:
        if field.get("required"):
            return f"Required field '{field.get('key')}' cannot be null."
        return None

    if ftype in ("text", "long_text", "image", "reference"):
        if not isinstance(value, str):
            return f"Expected string for {ftype} field."
        return None
    if ftype in ("number", "money"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"Expected number for {ftype} field."
        return None
    if ftype == "boolean":
        if not isinstance(value, bool):
            return "Expected boolean for boolean field."
        return None
    if ftype == "date":
        if not _is_valid_date_str(value):
            return "Expected YYYY-MM-DD date string for date field."
        return None
    if ftype == "enum":
        options = field.get("options")
        if not isinstance(value, str) or not isinstance(options, list) or value not in options:
            return "Expected one of the declared enum options."
        return None
    return None


def _check_structure(spec: dict[str, Any]) -> list[SpecError]:
    errors: list[SpecError] = []

    def add(code: str, parts: list[str | int], message: str) -> None:
        if len(errors) < MAX_ERRORS:
            errors.append(SpecError(code=code, path=json_pointer(parts), message=message))

    # 1. Entities: duplicate keys, duplicate field keys, display_field
    entity_fields: dict[str, dict[str, dict[str, Any]]] = {}
    entities = spec.get("entities")
    if isinstance(entities, list):
        for ei, ent in enumerate(entities):
            if not isinstance(ent, dict):
                continue
            ekey = ent.get("key")
            if isinstance(ekey, str):
                if ekey in entity_fields:
                    add("duplicate_key", ["entities", ei, "key"], f"Duplicate entity key '{ekey}'.")
                else:
                    entity_fields[ekey] = {}
            fields_map: dict[str, dict[str, Any]] = {}
            fields = ent.get("fields")
            if isinstance(fields, list):
                for fi, fld in enumerate(fields):
                    if not isinstance(fld, dict):
                        continue
                    fkey = fld.get("key")
                    if isinstance(fkey, str):
                        if fkey in fields_map:
                            add(
                                "duplicate_key",
                                ["entities", ei, "fields", fi, "key"],
                                f"Duplicate field key '{fkey}' in entity '{ekey}'.",
                            )
                        else:
                            fields_map[fkey] = fld
            if isinstance(ekey, str) and ekey in entity_fields and not entity_fields[ekey]:
                entity_fields[ekey] = fields_map

            display_field = ent.get("display_field")
            if isinstance(display_field, str) and display_field not in fields_map:
                add(
                    "unknown_reference",
                    ["entities", ei, "display_field"],
                    f"Unknown display_field '{display_field}' on entity '{ekey}'.",
                )

        # Second pass for reference fields (ref_entity can point to any entity)
        for ei, ent in enumerate(entities):
            if not isinstance(ent, dict):
                continue
            fields = ent.get("fields")
            if isinstance(fields, list):
                for fi, fld in enumerate(fields):
                    if not isinstance(fld, dict):
                        continue
                    if fld.get("type") == "reference":
                        ref_ent = fld.get("ref_entity")
                        if isinstance(ref_ent, str) and ref_ent not in entity_fields:
                            add(
                                "unknown_reference",
                                ["entities", ei, "fields", fi, "ref_entity"],
                                f"Unknown ref_entity '{ref_ent}'.",
                            )

    # 2. Personas: duplicate keys
    persona_keys: set[str] = set()
    personas = spec.get("personas")
    if isinstance(personas, list):
        for pi, persona in enumerate(personas):
            if not isinstance(persona, dict):
                continue
            pkey = persona.get("key")
            if isinstance(pkey, str):
                if pkey in persona_keys:
                    add("duplicate_key", ["personas", pi, "key"], f"Duplicate persona key '{pkey}'.")
                else:
                    persona_keys.add(pkey)

    # 3. Pages: duplicate keys
    page_keys: set[str] = set()
    pages = spec.get("pages")
    if isinstance(pages, list):
        for pi, page in enumerate(pages):
            if not isinstance(page, dict):
                continue
            pkey = page.get("key")
            if isinstance(pkey, str):
                if pkey in page_keys:
                    add("duplicate_key", ["pages", pi, "key"], f"Duplicate page key '{pkey}'.")
                else:
                    page_keys.add(pkey)

    # 4. Flows: duplicate keys
    flow_keys: set[str] = set()
    flows = spec.get("flows")
    if isinstance(flows, list):
        for fi, flow in enumerate(flows):
            if not isinstance(flow, dict):
                continue
            fkey = flow.get("key")
            if isinstance(fkey, str):
                if fkey in flow_keys:
                    add("duplicate_key", ["flows", fi, "key"], f"Duplicate flow key '{fkey}'.")
                else:
                    flow_keys.add(fkey)

    # 5. Page references (entity, visible_to, blocks, widgets, form, checkout)
    if isinstance(pages, list):
        for pi, page in enumerate(pages):
            if not isinstance(page, dict):
                continue
            page_ent = page.get("entity")
            if isinstance(page_ent, str) and page_ent not in entity_fields:
                add("unknown_reference", ["pages", pi, "entity"], f"Unknown entity '{page_ent}'.")

            visible_to = page.get("visible_to")
            if isinstance(visible_to, list):
                for vi, pkey in enumerate(visible_to):
                    if isinstance(pkey, str) and pkey not in persona_keys:
                        add(
                            "unknown_reference",
                            ["pages", pi, "visible_to", vi],
                            f"Unknown persona '{pkey}'.",
                        )

            blocks = page.get("blocks")
            if isinstance(blocks, list):
                for bi, block in enumerate(blocks):
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "button":
                        bflow = block.get("flow")
                        if isinstance(bflow, str) and bflow not in flow_keys:
                            add(
                                "unknown_reference",
                                ["pages", pi, "blocks", bi, "flow"],
                                f"Unknown flow '{bflow}'.",
                            )
                        bpage = block.get("page")
                        if isinstance(bpage, str) and bpage not in page_keys:
                            add(
                                "unknown_reference",
                                ["pages", pi, "blocks", bi, "page"],
                                f"Unknown page '{bpage}'.",
                            )

            widgets = page.get("widgets")
            if isinstance(widgets, list):
                for wi, widget in enumerate(widgets):
                    if not isinstance(widget, dict):
                        continue
                    went = widget.get("entity")
                    wtype = widget.get("type")
                    if isinstance(went, str) and went not in entity_fields:
                        add(
                            "unknown_reference",
                            ["pages", pi, "widgets", wi, "entity"],
                            f"Unknown entity '{went}'.",
                        )
                        continue
                    wfields = entity_fields.get(went, {}) if isinstance(went, str) else {}
                    if wtype == "stat":
                        wfield = widget.get("field")
                        if isinstance(wfield, str) and wfield not in wfields:
                            add(
                                "unknown_reference",
                                ["pages", pi, "widgets", wi, "field"],
                                f"Unknown field '{wfield}' on entity '{went}'.",
                            )
                    elif wtype in ("bar_chart", "line_chart", "pie_chart"):
                        group_by = widget.get("group_by")
                        if isinstance(group_by, str) and group_by not in wfields:
                            add(
                                "unknown_reference",
                                ["pages", pi, "widgets", wi, "group_by"],
                                f"Unknown field '{group_by}' on entity '{went}'.",
                            )
                        val = widget.get("value")
                        if isinstance(val, str) and val != "count" and val not in wfields:
                            add(
                                "unknown_reference",
                                ["pages", pi, "widgets", wi, "value"],
                                f"Unknown field '{val}' on entity '{went}'.",
                            )
                    elif wtype == "table":
                        cols = widget.get("columns")
                        if isinstance(cols, list):
                            for ci, col in enumerate(cols):
                                if isinstance(col, str) and col not in wfields:
                                    add(
                                        "unknown_reference",
                                        ["pages", pi, "widgets", wi, "columns", ci],
                                        f"Unknown field '{col}' on entity '{went}'.",
                                    )

            form = page.get("form")
            if isinstance(form, dict):
                submit_flow = form.get("submit_flow")
                if isinstance(submit_flow, str) and submit_flow not in flow_keys:
                    add(
                        "unknown_reference",
                        ["pages", pi, "form", "submit_flow"],
                        f"Unknown flow '{submit_flow}'.",
                    )
                form_fields = form.get("fields")
                pfields = entity_fields.get(page_ent, {}) if isinstance(page_ent, str) else {}
                if isinstance(form_fields, list):
                    for ffi, fkey in enumerate(form_fields):
                        if isinstance(fkey, str) and fkey not in pfields:
                            add(
                                "unknown_reference",
                                ["pages", pi, "form", "fields", ffi],
                                f"Unknown field '{fkey}' on page entity '{page_ent}'.",
                            )

            checkout = page.get("checkout")
            if isinstance(checkout, dict):
                cart_ent = checkout.get("cart_entity")
                if isinstance(cart_ent, str) and cart_ent not in entity_fields:
                    add(
                        "unknown_reference",
                        ["pages", pi, "checkout", "cart_entity"],
                        f"Unknown entity '{cart_ent}'.",
                    )
                else:
                    total_field = checkout.get("total_field")
                    cfields = entity_fields.get(cart_ent, {}) if isinstance(cart_ent, str) else {}
                    if isinstance(total_field, str) and total_field not in cfields:
                        add(
                            "unknown_reference",
                            ["pages", pi, "checkout", "total_field"],
                            f"Unknown field '{total_field}' on entity '{cart_ent}'.",
                        )
                pay_flow = checkout.get("pay_flow")
                if isinstance(pay_flow, str) and pay_flow not in flow_keys:
                    add(
                        "unknown_reference",
                        ["pages", pi, "checkout", "pay_flow"],
                        f"Unknown flow '{pay_flow}'.",
                    )

    # 6. Flow references (trigger.page, steps)
    if isinstance(flows, list):
        for fi, flow in enumerate(flows):
            if not isinstance(flow, dict):
                continue
            trigger = flow.get("trigger")
            if isinstance(trigger, dict):
                tpage = trigger.get("page")
                if isinstance(tpage, str) and tpage not in page_keys:
                    add(
                        "unknown_reference",
                        ["flows", fi, "trigger", "page"],
                        f"Unknown page '{tpage}'.",
                    )
            steps = flow.get("steps")
            if isinstance(steps, list):
                for si, step in enumerate(steps):
                    if not isinstance(step, dict):
                        continue
                    stype = step.get("type")
                    if stype in ("create_record", "update_record"):
                        sent = step.get("entity")
                        if isinstance(sent, str) and sent not in entity_fields:
                            add(
                                "unknown_reference",
                                ["flows", fi, "steps", si, "entity"],
                                f"Unknown entity '{sent}'.",
                            )
                        else:
                            sfields = entity_fields.get(sent, {}) if isinstance(sent, str) else {}
                            values = step.get("values")
                            if isinstance(values, dict):
                                for vkey in values:
                                    if vkey not in sfields:
                                        add(
                                            "unknown_reference",
                                            ["flows", fi, "steps", si, "values", vkey],
                                            f"Unknown field '{vkey}' on entity '{sent}'.",
                                        )
                    elif stype == "navigate":
                        spage = step.get("page")
                        if isinstance(spage, str) and spage not in page_keys:
                            add(
                                "unknown_reference",
                                ["flows", fi, "steps", si, "page"],
                                f"Unknown page '{spage}'.",
                            )
                    elif stype == "simulate_login":
                        spersona = step.get("persona")
                        if isinstance(spersona, str) and spersona not in persona_keys:
                            add(
                                "unknown_reference",
                                ["flows", fi, "steps", si, "persona"],
                                f"Unknown persona '{spersona}'.",
                            )

    # 7. Sample data: declared entities, unique record ids, declared fields, field types, total count <= 1000
    sample_data = spec.get("sample_data")
    if isinstance(sample_data, dict):
        total_records = 0
        for ekey, records in sample_data.items():
            if ekey not in entity_fields:
                add(
                    "unknown_reference",
                    ["sample_data", ekey],
                    f"Sample data references undeclared entity '{ekey}'.",
                )
                continue
            if not isinstance(records, list):
                continue
            total_records += len(records)
            seen_ids: set[str] = set()
            efields = entity_fields[ekey]
            for ri, rec in enumerate(records):
                if not isinstance(rec, dict):
                    continue
                rid = rec.get("id")
                if isinstance(rid, str):
                    if rid in seen_ids:
                        add(
                            "duplicate_record_id",
                            ["sample_data", ekey, ri, "id"],
                            f"Duplicate record id '{rid}' in entity '{ekey}'.",
                        )
                    else:
                        seen_ids.add(rid)
                for fkey, fval in rec.items():
                    if fkey == "id":
                        continue
                    if fkey not in efields:
                        add(
                            "unknown_reference",
                            ["sample_data", ekey, ri, fkey],
                            f"Sample data field '{fkey}' is not declared on entity '{ekey}'.",
                        )
                        continue
                    mismatch = _check_field_value_type(efields[fkey], fval)
                    if mismatch is not None:
                        add("type_mismatch", ["sample_data", ekey, ri, fkey], mismatch)

        if total_records > MAX_TOTAL_SAMPLE_RECORDS:
            add(
                "schema",
                ["sample_data"],
                f"Total sample_data records ({total_records}) exceeds maximum of {MAX_TOTAL_SAMPLE_RECORDS}.",
            )

    return errors


def validate(spec: object) -> list[SpecError]:
    """Validate a candidate PoC spec: JSON Schema -> structure -> safety.

    Never raises on malformed input. Caps the returned list at 50 errors.
    """
    if not isinstance(spec, dict):
        return [SpecError(code="schema", path="", message="PoC spec must be a JSON object.")]

    errors: list[SpecError] = []

    # (a) JSON Schema validation
    validator = _get_validator()
    for err in validator.iter_errors(spec):
        path = json_pointer([str(p) if isinstance(p, str) else int(p) for p in err.absolute_path])
        errors.append(SpecError(code="schema", path=path, message=err.message))
        if len(errors) >= MAX_ERRORS:
            return errors[:MAX_ERRORS]

    # (b) Structural checks
    struct_errors = _check_structure(spec)
    errors.extend(struct_errors)
    if len(errors) >= MAX_ERRORS:
        return errors[:MAX_ERRORS]

    # (c) Safety checks
    safety_errors = safety.check(spec)
    errors.extend(safety_errors)

    return errors[:MAX_ERRORS]
