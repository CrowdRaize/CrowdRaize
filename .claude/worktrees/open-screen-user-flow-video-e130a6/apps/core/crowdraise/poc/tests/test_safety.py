# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F01 safety checks tests (POC-T03 through POC-T08)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from crowdraise.poc.spec import register_content_check, validate

REPO_ROOT = Path(__file__).resolve().parents[5]
BASE_FIXTURE = REPO_ROOT / "packages" / "poc-spec" / "poc_spec" / "fixtures" / "valid" / "01_marketplace.json"


def _spec() -> dict:
    return copy.deepcopy(json.loads(BASE_FIXTURE.read_text(encoding="utf-8")))


def test_poc_t03_safety_strings_reject_markup_schemes_control_chars_and_length() -> None:
    cases = [
        ("<b>bold</b>", "<b>"),
        ("Click javascript:alert(1)", "javascript:"),
        ("data:text/html,hi", "data:text/html"),
        ("bad\x07bell", "\x07"),
        ("x" * 2001, "x" * 100),
    ]
    for offending, needle in cases:
        s = _spec()
        s["pages"][0]["blocks"][1]["text"] = offending
        errors = validate(s)
        safety_errs = [e for e in errors if e.code.startswith("safety_")]
        assert safety_errs, f"Expected safety error for {offending[:30]!r}, got {errors}"
        assert any(e.path == "/pages/0/blocks/1/text" for e in safety_errs)
        for err in safety_errs:
            assert needle not in err.message


def test_poc_t04_svg_logo_rejects_unsafe_markup_and_accepts_clean_svg() -> None:
    bad_svgs = [
        '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><circle cx="10" cy="10" r="5"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" href="https://evil.example/x"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="5" style="fill:red"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="5" fill="url(https://evil.example/g)"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg">' + ("<circle cx='1' cy='1' r='1'/>" * 800) + "</svg>",
    ]
    for svg in bad_svgs:
        s = _spec()
        s["branding"]["logo"] = {"kind": "svg", "svg": svg}
        errors = validate(s)
        assert any(e.code == "safety_svg" and e.path == "/branding/logo/svg" for e in errors), (
            f"Expected safety_svg for {svg[:60]!r}, got {errors}"
        )

    clean = _spec()
    clean["branding"]["logo"] = {
        "kind": "svg",
        "svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="28" fill="#2563EB"/><text x="32" y="38" fill="#FFFFFF" text-anchor="middle">HL</text></svg>',
    }
    assert validate(clean) == []


def test_poc_t05_image_urls_and_external_urls_in_text() -> None:
    # Allow-listed host accepted
    s = _spec()
    s["pages"][0]["blocks"][2]["src"] = "https://images.unsplash.com/photo-12345"
    assert validate(s) == []

    # file:<uuid> accepted
    s = _spec()
    s["pages"][0]["blocks"][2]["src"] = "file:12345678-1234-1234-1234-123456789abc"
    assert validate(s) == []

    # Other host rejected
    s = _spec()
    s["pages"][0]["blocks"][2]["src"] = "https://evil.example/x.png"
    errors = validate(s)
    assert any(e.code == "safety_image_url" and e.path == "/pages/0/blocks/2/src" for e in errors)

    # http:// rejected even on allow-listed host
    s = _spec()
    s["pages"][0]["blocks"][2]["src"] = "http://images.unsplash.com/photo-12345"
    errors = validate(s)
    assert any(e.code == "safety_image_url" and e.path == "/pages/0/blocks/2/src" for e in errors)

    # URL in plain text field rejected with safety_url
    s = _spec()
    s["pages"][0]["blocks"][1]["text"] = "See https://example.com/details"
    errors = validate(s)
    assert any(e.code == "safety_url" and e.path == "/pages/0/blocks/1/text" for e in errors)


def test_poc_t06_jsonlogic_allowlist_depth_nodes_and_var_paths() -> None:
    # Allowed expression passes
    s = _spec()
    s["flows"][0]["steps"][0]["expr"] = {
        "if": [{">=": [{"var": "inputs.amount"}, 10]}, {"+": [{"var": "inputs.amount"}, 5]}, 0]
    }
    assert validate(s) == []

    # Disallowed operators: log, map
    for bad_expr in ({"log": 1}, {"map": [[{"var": "inputs.items"}], {"+": [{"var": "vars.x"}, 1]}]}):
        s = _spec()
        s["flows"][0]["steps"][0]["expr"] = bad_expr
        errors = validate(s)
        assert any(e.code == "safety_jsonlogic" and e.path == "/flows/0/steps/0/expr" for e in errors)

    # Nesting depth 7 rejected
    deep: dict = {"+": [1, 2]}
    for _ in range(6):
        deep = {"+": [deep, 1]}
    s = _spec()
    s["flows"][0]["steps"][0]["expr"] = deep
    errors = validate(s)
    assert any(e.code == "safety_jsonlogic" and e.path == "/flows/0/steps/0/expr" for e in errors)

    # > 40 nodes rejected
    s = _spec()
    s["flows"][0]["steps"][0]["expr"] = {"+": [1] * 41}
    errors = validate(s)
    assert any(e.code == "safety_jsonlogic" and e.path == "/flows/0/steps/0/expr" for e in errors)

    # var path outside allowed prefixes rejected
    s = _spec()
    s["flows"][0]["steps"][0]["expr"] = {"var": "system.secret"}
    errors = validate(s)
    assert any(e.code == "safety_jsonlogic" and e.path == "/flows/0/steps/0/expr" for e in errors)


def test_poc_t07_banned_terms_whole_word_and_content_check_hook() -> None:
    # Whole-word banned phrase triggers safety_banned_content without echoing term
    s = _spec()
    s["pages"][0]["blocks"][1]["text"] = "We promise Guaranteed Returns for all backers."
    errors = validate(s)
    banned = [e for e in errors if e.code == "safety_banned_content"]
    assert len(banned) == 1
    assert banned[0].path == "/pages/0/blocks/1/text"
    assert "guaranteed returns" not in banned[0].message.lower()

    # Substring inside another word does NOT trigger ("no risk" inside "techno risksx" or "monorisk")
    s_clean = _spec()
    s_clean["pages"][0]["blocks"][1]["text"] = "Track monorisk metrics for your project."
    assert validate(s_clean) == []

    # Registered content check hook honoured
    register_content_check(lambda text: "custom_forbidden_phrase" in text.lower())
    s_hook = _spec()
    s_hook["pages"][0]["blocks"][1]["text"] = "Contains CUSTOM_FORBIDDEN_PHRASE here."
    errors = validate(s_hook)
    assert any(e.code == "safety_banned_content" and e.path == "/pages/0/blocks/1/text" for e in errors)


def test_poc_t08_forbidden_keys_in_personas() -> None:
    for bad_key in ("password", "token"):
        s = _spec()
        s["personas"][0][bad_key] = "supersecret"
        errors = validate(s)
        assert any(e.code == "safety_forbidden_key" and e.path == f"/personas/0/{bad_key}" for e in errors)
