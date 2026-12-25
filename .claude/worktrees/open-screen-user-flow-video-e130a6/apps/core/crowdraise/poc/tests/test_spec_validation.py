# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F01 spec schema, structural validation, and schema sync tests (POC-T01, T02, T09)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from crowdraise.platform.errors import DomainError
from crowdraise.poc.spec import validate, validate_or_raise

REPO_ROOT = Path(__file__).resolve().parents[5]
FIXTURES_DIR = REPO_ROOT / "packages" / "poc-spec" / "poc_spec" / "fixtures"
VALID_DIR = FIXTURES_DIR / "valid"
INVALID_DIR = FIXTURES_DIR / "invalid"
EXPECTED_PATH = FIXTURES_DIR / "expected.json"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_poc_schema.py"
AI_SCHEMA_COPY = REPO_ROOT / "packages" / "schemas" / "poc" / "poc_spec.v1.json"


def _base_valid_spec() -> dict:
    return json.loads((VALID_DIR / "01_marketplace.json").read_text(encoding="utf-8"))


def test_poc_t01_all_valid_and_invalid_fixtures_match_expected() -> None:
    valid_files = sorted(VALID_DIR.glob("*.json"))
    assert len(valid_files) >= 10
    for vf in valid_files:
        data = json.loads(vf.read_text(encoding="utf-8"))
        errors = validate(data)
        assert errors == [], f"Valid fixture {vf.name} failed: {errors}"

    expected: dict[str, list[str]] = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    invalid_files = sorted(INVALID_DIR.glob("*.json"))
    assert len(invalid_files) >= 30
    assert set(f.name for f in invalid_files) == set(expected.keys())

    for inv in invalid_files:
        data = json.loads(inv.read_text(encoding="utf-8"))
        errors = validate(data)
        assert errors, f"Invalid fixture {inv.name} unexpectedly passed"
        got_codes = sorted({e.code for e in errors})
        assert got_codes == sorted(expected[inv.name]), f"{inv.name}: got {got_codes}, expected {expected[inv.name]}"
        for err in errors:
            assert err.path == "" or err.path.startswith("/"), f"{inv.name}: invalid JSON Pointer {err.path!r}"


def test_poc_t02_non_object_inputs_and_700kb_spec_never_raise() -> None:
    for bad_input in (None, [], "not an object", 42, True):
        errors = validate(bad_input)
        assert len(errors) == 1
        assert errors[0].code == "schema"
        assert errors[0].path == ""

    with pytest.raises(DomainError) as exc_info:
        validate_or_raise("not an object")
    assert exc_info.value.code == "poc_spec_invalid"
    assert exc_info.value.status == 422
    assert len(exc_info.value.details["errors"]) == 1

    # 700 KB valid-shaped spec returns safety_size
    spec = _base_valid_spec()
    desc = "Valid sample text for size limit test. " * 40
    spec["entities"].extend(
        [
            {
                "key": f"notes_{k}",
                "label": f"Notes {k}",
                "display_field": "body",
                "fields": [{"key": "body", "label": "Body", "type": "long_text", "required": True, "hidden": False}],
            }
            for k in range(3)
        ]
    )
    for k in range(3):
        spec["sample_data"][f"notes_{k}"] = []
    idx = 0
    while len(json.dumps(spec, separators=(",", ":")).encode("utf-8")) < 700 * 1024:
        spec["sample_data"][f"notes_{(idx // 190) % 3}"].append({"id": f"r-{idx}", "body": desc})
        idx += 1

    errors = validate(spec)
    assert [e.code for e in errors] == ["safety_size"]


def test_poc_t09_sync_poc_schema_check_passes_and_detects_drift() -> None:
    res = subprocess.run([sys.executable, str(SYNC_SCRIPT), "--check"], capture_output=True, text=True)  # noqa: S603
    assert res.returncode == 0, res.stderr

    original = AI_SCHEMA_COPY.read_bytes()
    try:
        AI_SCHEMA_COPY.write_bytes(original + b" ")
        drift = subprocess.run([sys.executable, str(SYNC_SCRIPT), "--check"], capture_output=True, text=True)  # noqa: S603
        assert drift.returncode == 1
    finally:
        AI_SCHEMA_COPY.write_bytes(original)

    after = subprocess.run([sys.executable, str(SYNC_SCRIPT), "--check"], capture_output=True, text=True)  # noqa: S603
    assert after.returncode == 0
