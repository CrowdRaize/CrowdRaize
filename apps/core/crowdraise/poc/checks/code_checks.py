# ruff: noqa: E501
"""Deterministic code checks 1–8 for PoC specs (Appendix E, POC-F15)."""

from __future__ import annotations

import copy
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from crowdraise.poc.checks.contrast import best_text_contrast, contrast_ratio
from crowdraise.poc.models import PocTemplate
from poc_spec.engine import InMemoryState, coerce_and_validate_record, run_flow

MAX_FINDINGS_PER_CHECK = 20
MEANINGFUL_EFFECT_TYPES = frozenset(
    {"record_created", "record_updated", "navigate", "payment_simulated", "persona_changed"}
)

_PLACEHOLDER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsample\s+\d+\b", re.IGNORECASE),
    re.compile(r"\blorem\b", re.IGNORECASE),
    re.compile(r"\bipsum\b", re.IGNORECASE),
    re.compile(r"test@", re.IGNORECASE),
    re.compile(r"example\.com", re.IGNORECASE),
    re.compile(r"\bfoo\b", re.IGNORECASE),
    re.compile(r"\bbar\b", re.IGNORECASE),
    re.compile(r"\bxxx\b", re.IGNORECASE),
    re.compile(r"\btodo\b", re.IGNORECASE),
    re.compile(r"\btbd\b", re.IGNORECASE),
    re.compile(r"\bn/a\b", re.IGNORECASE),
    re.compile(r"\basdf\b", re.IGNORECASE),
    re.compile(r"\bjohn\s+doe\b", re.IGNORECASE),
    re.compile(r"\bjane\s+doe\b", re.IGNORECASE),
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _extract_keys(items: list[Any]) -> list[str]:
    keys: list[str] = []
    for item in items:
        if isinstance(item, str):
            keys.append(item)
        elif isinstance(item, dict) and isinstance(item.get("key"), str):
            keys.append(item["key"])
    return keys


def _entity_map(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(e["key"]): e for e in (spec.get("entities") or []) if isinstance(e, dict) and isinstance(e.get("key"), str)
    }


def _sample_records(spec: dict[str, Any], entity_key: str) -> list[dict[str, Any]]:
    sd = spec.get("sample_data")
    if not isinstance(sd, dict):
        return []
    recs = sd.get(entity_key)
    return [r for r in recs if isinstance(r, dict)] if isinstance(recs, list) else []


def check_reachability(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Check 1 (hard): every page is reachable from nav/entry via button blocks or flow navigate steps."""
    pages = [p for p in (spec.get("pages") or []) if isinstance(p, dict) and isinstance(p.get("key"), str)]
    if not pages:
        return [{"path": "/pages", "message": "Spec defines no pages."}]

    page_keys = [str(p["key"]) for p in pages]
    page_index = {str(p["key"]): i for i, p in enumerate(pages)}
    reachable: set[str] = set()

    # Entry page: first landing page or first page
    entry = next((str(p["key"]) for p in pages if p.get("type") == "landing"), page_keys[0])
    reachable.add(entry)
    for p in pages:
        nav = p.get("nav")
        if isinstance(nav, dict) and nav.get("show") is True:
            reachable.add(str(p["key"]))

    # Any page targeted by a button block's `page` or any flow's `navigate` step is reachable
    for p in pages:
        for block in p.get("blocks") or []:
            if isinstance(block, dict) and block.get("type") == "button":
                target = block.get("page")
                if isinstance(target, str) and target in page_index:
                    reachable.add(target)

    for flow in spec.get("flows") or []:
        if not isinstance(flow, dict):
            continue
        for step in flow.get("steps") or []:
            if isinstance(step, dict) and step.get("type") == "navigate":
                target = step.get("page")
                if isinstance(target, str) and target in page_index:
                    reachable.add(target)

    findings: list[dict[str, str]] = []
    for p in pages:
        pk = str(p["key"])
        if pk not in reachable:
            findings.append(
                {
                    "path": f"/pages/{page_index[pk]}",
                    "message": f"Page '{pk}' is not reachable from navigation, buttons, or flows.",
                }
            )
    return findings[:MAX_FINDINGS_PER_CHECK]


def check_data_bindings(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Check 2 (hard): list >= 5 records, dashboard >= 10 records (entity or widgets sum), detail >= 1."""
    findings: list[dict[str, str]] = []
    pages = spec.get("pages") or []
    for idx, page in enumerate(pages):
        if not isinstance(page, dict):
            continue
        ptype = page.get("type")
        ent = page.get("entity")
        if ptype == "list":
            if not isinstance(ent, str) or len(_sample_records(spec, ent)) < 5:
                count = len(_sample_records(spec, ent)) if isinstance(ent, str) else 0
                findings.append(
                    {
                        "path": f"/pages/{idx}",
                        "message": f"List page '{page.get('key')}' requires at least 5 sample records (found {count}).",
                    }
                )
        elif ptype == "dashboard":
            if isinstance(ent, str) and ent:
                total = len(_sample_records(spec, ent))
            else:
                widget_entities = {
                    str(w["entity"])
                    for w in (page.get("widgets") or [])
                    if isinstance(w, dict) and isinstance(w.get("entity"), str) and w["entity"]
                }
                total = sum(len(_sample_records(spec, we)) for we in widget_entities)
            if total < 10:
                findings.append(
                    {
                        "path": f"/pages/{idx}",
                        "message": f"Dashboard page '{page.get('key')}' requires at least 10 sample records (found {total}).",
                    }
                )
        elif ptype == "detail":
            if not isinstance(ent, str) or len(_sample_records(spec, ent)) < 1:
                findings.append(
                    {
                        "path": f"/pages/{idx}",
                        "message": f"Detail page '{page.get('key')}' requires at least 1 sample record.",
                    }
                )
    return findings[:MAX_FINDINGS_PER_CHECK]


def check_records_valid(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Check 3 (hard): every record validates with engine coercions, enums, references, and display_field."""
    findings: list[dict[str, str]] = []
    emap = _entity_map(spec)
    ids_by_entity: dict[str, set[str]] = {
        ek: {str(r["id"]) for r in _sample_records(spec, ek) if "id" in r} for ek in emap
    }

    for ek, ent_def in emap.items():
        display_field = ent_def.get("display_field")
        fields = [f for f in (ent_def.get("fields") or []) if isinstance(f, dict)]
        records = _sample_records(spec, ek)
        for r_idx, rec in enumerate(records):
            rec_path = f"/sample_data/{ek}/{r_idx}"
            _, field_errors = coerce_and_validate_record(
                ent_def,
                {k: v for k, v in rec.items() if k != "id"},
                existing_records_by_entity={k: _sample_records(spec, k) for k in emap},
                partial=False,
            )
            for fk_err, msgs in field_errors.items():
                findings.append({"path": f"{rec_path}/{fk_err}", "message": "; ".join(msgs)})
            if len(findings) >= MAX_FINDINGS_PER_CHECK:
                return findings

            if isinstance(display_field, str) and display_field:
                val = rec.get(display_field)
                if val is None or (isinstance(val, str) and not val.strip()):
                    findings.append(
                        {
                            "path": f"{rec_path}/{display_field}",
                            "message": f"Display field '{display_field}' must be non-empty.",
                        }
                    )

            for f in fields:
                fk = str(f.get("key", ""))
                val = rec.get(fk)
                if val is None or val == "":
                    continue
                if f.get("type") == "reference":
                    ref_ent = f.get("ref_entity")
                    if not isinstance(ref_ent, str) or str(val) not in ids_by_entity.get(ref_ent, set()):
                        findings.append(
                            {
                                "path": f"{rec_path}/{fk}",
                                "message": f"Dangling reference '{val}' to entity '{ref_ent}'.",
                            }
                        )
                if len(findings) >= MAX_FINDINGS_PER_CHECK:
                    return findings

    return findings[:MAX_FINDINGS_PER_CHECK]


def _walk_strings(node: Any, path: str, out: list[tuple[str, str]]) -> None:
    if isinstance(node, str):
        out.append((path, node))
    elif isinstance(node, dict):
        for k, v in node.items():
            _walk_strings(v, f"{path}/{k}", out)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _walk_strings(item, f"{path}/{i}", out)


def check_no_placeholder_data(
    spec: dict[str, Any],
    *,
    context: dict[str, Any] | None = None,
    today: date | None = None,
) -> list[dict[str, str]]:
    """Check 4 (soft): no placeholder text, no duplicate records, currency match, plausible dates, valid money."""
    findings: list[dict[str, str]] = []
    ref_today = today or date.today()

    # 1. Placeholder strings anywhere in branding, pages, sample_data
    strings: list[tuple[str, str]] = []
    for section in ("branding", "pages", "sample_data"):
        if section in spec:
            _walk_strings(spec[section], f"/{section}", strings)
    for spath, text in strings:
        for pat in _PLACEHOLDER_PATTERNS:
            if pat.search(text):
                findings.append({"path": spath, "message": f"Placeholder text detected matching '{pat.pattern}'."})
                break
        if len(findings) >= MAX_FINDINGS_PER_CHECK:
            return findings

    # 2. Duplicate records (excluding `id`) per entity + date range + money checks
    emap = _entity_map(spec)
    for ek, ent_def in emap.items():
        fields_by_key = {str(f["key"]): f for f in (ent_def.get("fields") or []) if isinstance(f, dict) and "key" in f}
        seen_payloads: set[str] = set()
        for r_idx, rec in enumerate(_sample_records(spec, ek)):
            without_id = {k: v for k, v in rec.items() if k != "id"}
            sig = json.dumps(without_id, sort_keys=True, separators=(",", ":"))
            if sig in seen_payloads:
                findings.append(
                    {"path": f"/sample_data/{ek}/{r_idx}", "message": f"Duplicate record in entity '{ek}'."}
                )
            else:
                seen_payloads.add(sig)

            for fk, fdef in fields_by_key.items():
                val = rec.get(fk)
                if val is None or val == "":
                    continue
                ftype = fdef.get("type")
                if ftype == "date" and isinstance(val, str) and _DATE_RE.match(val):
                    try:
                        parsed_date = date.fromisoformat(val[:10])
                        delta_days = abs((parsed_date - ref_today).days)
                        if delta_days > 731:
                            findings.append(
                                {
                                    "path": f"/sample_data/{ek}/{r_idx}/{fk}",
                                    "message": f"Date '{val}' is more than 2 years from {ref_today.isoformat()}.",
                                }
                            )
                    except ValueError:
                        pass
                elif ftype == "money":
                    try:
                        dec = Decimal(str(val))
                        exp = dec.as_tuple().exponent
                        if dec < 0 or (isinstance(exp, int) and exp < -2):
                            findings.append(
                                {
                                    "path": f"/sample_data/{ek}/{r_idx}/{fk}",
                                    "message": f"Money value '{val}' must be non-negative with at most 2 decimals.",
                                }
                            )
                    except (InvalidOperation, ValueError):
                        findings.append(
                            {
                                "path": f"/sample_data/{ek}/{r_idx}/{fk}",
                                "message": f"Money value '{val}' is not a valid number.",
                            }
                        )
                if len(findings) >= MAX_FINDINGS_PER_CHECK:
                    return findings

    # 3. Currency match against startup context if provided
    if isinstance(context, dict):
        content = context.get("content") if isinstance(context.get("content"), dict) else context
        funding = content.get("funding") if isinstance(content, dict) else None
        expected_ccy = funding.get("currency") if isinstance(funding, dict) else None
        if isinstance(expected_ccy, str) and len(expected_ccy) == 3:
            if str(spec.get("currency") or "").upper() != expected_ccy.upper():
                findings.append(
                    {
                        "path": "/currency",
                        "message": f"Spec currency '{spec.get('currency')}' does not match startup currency '{expected_ccy.upper()}'.",
                    }
                )

    return findings[:MAX_FINDINGS_PER_CHECK]


def _default_value_for_field(
    field: dict[str, Any],
    spec: dict[str, Any],
    ref_today: date,
) -> Any:
    ftype = field.get("type")
    if ftype in ("text", "long_text"):
        return "Demo text"
    if ftype == "number":
        return 1
    if ftype == "money":
        return 10
    if ftype == "date":
        return ref_today.isoformat()
    if ftype == "enum":
        opts = field.get("options") or []
        return opts[0] if opts else "option"
    if ftype == "boolean":
        return True
    if ftype == "reference":
        ref_ent = field.get("ref_entity")
        recs = _sample_records(spec, ref_ent) if isinstance(ref_ent, str) else []
        return str(recs[0]["id"]) if recs and "id" in recs[0] else "ref-1"
    return "Demo"


def _build_flow_inputs_and_context(
    spec: dict[str, Any],
    flow: dict[str, Any],
    ref_today: date,
) -> tuple[dict[str, Any], dict[str, Any]]:
    emap = _entity_map(spec)
    pages_by_key = {
        str(p["key"]): p for p in (spec.get("pages") or []) if isinstance(p, dict) and isinstance(p.get("key"), str)
    }
    raw_trigger = flow.get("trigger")
    trigger: dict[str, Any] = raw_trigger if isinstance(raw_trigger, dict) else {}
    trig_page = pages_by_key.get(str(trigger.get("page") or ""))

    inputs: dict[str, Any] = {}
    ctx: dict[str, Any] = {}

    if isinstance(trig_page, dict):
        ent_key = trig_page.get("entity")
        if isinstance(ent_key, str) and ent_key in emap:
            recs = _sample_records(spec, ent_key)
            if recs and "id" in recs[0]:
                ctx["record_id"] = str(recs[0]["id"])

        form = trig_page.get("form")
        if isinstance(form, dict):
            form_ent_key = form.get("entity") or ent_key
            ent_def = emap.get(str(form_ent_key or ""))
            fields_by_key = (
                {str(f["key"]): f for f in (ent_def.get("fields") or []) if isinstance(f, dict) and "key" in f}
                if ent_def
                else {}
            )
            form_fields = form.get("fields") or list(fields_by_key.keys())
            for ff in form_fields:
                fk = ff["key"] if isinstance(ff, dict) and "key" in ff else str(ff)
                fdef = fields_by_key.get(fk, {"key": fk, "type": "text"})
                inputs[fk] = _default_value_for_field(fdef, spec, ref_today)

    # Fill any other `inputs.<name>` referenced by the flow from the matching entity field (or a text default)
    all_fields: dict[str, dict[str, Any]] = {}
    for ent_def in emap.values():
        for f in ent_def.get("fields") or []:
            if isinstance(f, dict) and "key" in f:
                all_fields.setdefault(str(f["key"]), f)
    for name in re.findall(r"inputs\.([A-Za-z0-9_]+)", json.dumps(flow)):
        if name not in inputs:
            inputs[name] = _default_value_for_field(
                all_fields.get(name, {"key": name, "type": "text"}), spec, ref_today
            )
    if "record_id" not in ctx:
        for step in flow.get("steps") or []:
            if isinstance(step, dict) and step.get("type") == "update_record":
                recs = _sample_records(spec, str(step.get("entity") or ""))
                if recs and "id" in recs[0]:
                    ctx["record_id"] = str(recs[0]["id"])
                    inputs.setdefault("record_id", str(recs[0]["id"]))
                break

    return inputs, ctx


def check_flows_run(
    spec: dict[str, Any],
    *,
    today: date | None = None,
) -> tuple[list[dict[str, str]], dict[str, dict[str, Any]]]:
    """Check 5 (hard): execute every flow with `poc_spec.engine.run_flow` on fresh `InMemoryState`."""
    findings: list[dict[str, str]] = []
    outcomes: dict[str, dict[str, Any]] = {}
    ref_today = today or date.today()
    page_keys = {str(p["key"]) for p in (spec.get("pages") or []) if isinstance(p, dict) and "key" in p}
    flows = spec.get("flows") or []

    for idx, flow in enumerate(flows):
        if not isinstance(flow, dict) or not isinstance(flow.get("key"), str):
            continue
        fkey = str(flow["key"])
        inputs, ctx = _build_flow_inputs_and_context(spec, flow, ref_today)
        state = InMemoryState(copy.deepcopy(spec.get("sample_data") or {}))
        res = run_flow(spec, fkey, state, inputs=inputs, context=ctx)
        if not res.ok:
            reason = (res.error or {}).get("reason", "Flow execution failed.")
            findings.append({"path": f"/flows/{idx}", "message": f"Flow '{fkey}' failed: {reason}"})
            outcomes[fkey] = {"ok": False, "effects": []}
            continue

        # Verify navigate targets exist
        nav_ok = True
        for eff in res.effects:
            if eff.get("type") == "navigate" and eff.get("page") not in page_keys:
                findings.append(
                    {
                        "path": f"/flows/{idx}",
                        "message": f"Flow '{fkey}' navigated to unknown page '{eff.get('page')}'.",
                    }
                )
                nav_ok = False
        outcomes[fkey] = {"ok": nav_ok, "effects": list(res.effects)}

    return findings[:MAX_FINDINGS_PER_CHECK], outcomes


def check_template_conformance(
    spec: dict[str, Any],
    template: PocTemplate,
    flow_outcomes: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    """Check 6 (hard): template key, required pages/flows (with real effect)/personas, and min_records."""
    findings: list[dict[str, str]] = []

    if spec.get("template") != template.key:
        findings.append(
            {
                "path": "/template",
                "message": f"Spec template '{spec.get('template')}' does not match '{template.key}'.",
            }
        )

    present_page_types = {str(p.get("type")) for p in (spec.get("pages") or []) if isinstance(p, dict)}
    for req_type in _extract_keys(template.required_pages or []):
        if req_type not in present_page_types:
            findings.append({"path": "/pages", "message": f"Missing required page type '{req_type}'."})

    present_flows = {str(f["key"]) for f in (spec.get("flows") or []) if isinstance(f, dict) and "key" in f}
    for req_flow in _extract_keys(template.required_flows or []):
        if req_flow not in present_flows:
            findings.append({"path": "/flows", "message": f"Missing required flow '{req_flow}'."})
        else:
            outcome = flow_outcomes.get(req_flow)
            if not outcome or not outcome.get("ok"):
                findings.append(
                    {"path": "/flows", "message": f"Required flow '{req_flow}' did not pass execution check."}
                )
            else:
                eff_types = {str(e.get("type")) for e in outcome.get("effects") or []}
                if not (eff_types & MEANINGFUL_EFFECT_TYPES):
                    findings.append(
                        {
                            "path": "/flows",
                            "message": f"Required flow '{req_flow}' produced no meaningful state/navigation effect.",
                        }
                    )

    present_personas = {str(p["key"]) for p in (spec.get("personas") or []) if isinstance(p, dict) and "key" in p}
    for req_persona in _extract_keys(template.required_personas or []):
        if req_persona not in present_personas:
            findings.append({"path": "/personas", "message": f"Missing required persona '{req_persona}'."})

    for ent_key, min_count in (template.min_records or {}).items():
        actual = len(_sample_records(spec, str(ent_key)))
        if actual < int(min_count):
            findings.append(
                {
                    "path": f"/sample_data/{ent_key}",
                    "message": f"Entity '{ent_key}' has {actual} records; template requires at least {min_count}.",
                }
            )

    return findings[:MAX_FINDINGS_PER_CHECK]


def check_forms_and_logins(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Check 7 (hard): form submit_flow creates/updates, checkout pay_flow simulates payment, login personas exist."""
    findings: list[dict[str, str]] = []
    flows_by_key = {
        str(f["key"]): f for f in (spec.get("flows") or []) if isinstance(f, dict) and isinstance(f.get("key"), str)
    }
    persona_keys = {str(p["key"]) for p in (spec.get("personas") or []) if isinstance(p, dict) and "key" in p}

    for idx, page in enumerate(spec.get("pages") or []):
        if not isinstance(page, dict):
            continue
        ptype = page.get("type")
        if ptype == "form":
            form = page.get("form")
            submit_flow = form.get("submit_flow") if isinstance(form, dict) else None
            if not isinstance(submit_flow, str) or submit_flow not in flows_by_key:
                findings.append(
                    {
                        "path": f"/pages/{idx}/form/submit_flow",
                        "message": f"Form page '{page.get('key')}' must reference an existing submit_flow.",
                    }
                )
            else:
                ops = {
                    str(st.get("type")) for st in (flows_by_key[submit_flow].get("steps") or []) if isinstance(st, dict)
                }
                if not (ops & {"create_record", "update_record"}):
                    findings.append(
                        {
                            "path": f"/pages/{idx}/form/submit_flow",
                            "message": f"Form submit_flow '{submit_flow}' must include create_record or update_record.",
                        }
                    )
        elif ptype == "checkout":
            checkout_cfg = page.get("checkout")
            pay_flow = checkout_cfg.get("pay_flow") if isinstance(checkout_cfg, dict) else None
            if not isinstance(pay_flow, str) or pay_flow not in flows_by_key:
                findings.append(
                    {
                        "path": f"/pages/{idx}/checkout/pay_flow",
                        "message": f"Checkout page '{page.get('key')}' must reference an existing pay_flow.",
                    }
                )
            else:
                ops = {
                    str(st.get("type")) for st in (flows_by_key[pay_flow].get("steps") or []) if isinstance(st, dict)
                }
                if "simulate_payment" not in ops:
                    findings.append(
                        {
                            "path": f"/pages/{idx}/checkout/pay_flow",
                            "message": f"Checkout pay_flow '{pay_flow}' must include a simulate_payment step.",
                        }
                    )

    for f_idx, flow in enumerate(spec.get("flows") or []):
        if not isinstance(flow, dict):
            continue
        for s_idx, step in enumerate(flow.get("steps") or []):
            if isinstance(step, dict) and step.get("type") == "simulate_login":
                persona = step.get("persona")
                if not isinstance(persona, str) or persona not in persona_keys:
                    findings.append(
                        {
                            "path": f"/flows/{f_idx}/steps/{s_idx}",
                            "message": f"simulate_login references unknown persona '{persona}'.",
                        }
                    )

    return findings[:MAX_FINDINGS_PER_CHECK]


def check_contrast(spec: dict[str, Any]) -> list[dict[str, str]]:
    """Check 8 (soft): WCAG >= 4.5:1 for text on background, and white/black text on primary & secondary."""
    findings: list[dict[str, str]] = []
    colors = (spec.get("branding") or {}).get("colors") or {}
    if not isinstance(colors, dict):
        return []

    text_c = str(colors.get("text") or "")
    bg_c = str(colors.get("background") or "")
    if text_c and bg_c:
        try:
            ratio = contrast_ratio(text_c, bg_c)
            if ratio < 4.5:
                findings.append(
                    {
                        "path": "/branding/colors/text",
                        "message": f"Text/background contrast ratio is {ratio:.2f}:1 (minimum 4.5:1).",
                    }
                )
        except ValueError as exc:
            findings.append({"path": "/branding/colors", "message": str(exc)})

    for key in ("primary", "secondary"):
        color_val = str(colors.get(key) or "")
        if color_val:
            try:
                ratio = best_text_contrast(color_val)
                if ratio < 4.5:
                    findings.append(
                        {
                            "path": f"/branding/colors/{key}",
                            "message": f"Button contrast on '{key}' ({color_val}) is {ratio:.2f}:1 (minimum 4.5:1).",
                        }
                    )
            except ValueError as exc:
                findings.append({"path": f"/branding/colors/{key}", "message": str(exc)})

    return findings[:MAX_FINDINGS_PER_CHECK]
