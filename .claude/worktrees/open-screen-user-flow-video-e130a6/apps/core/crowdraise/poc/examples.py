"""Example PoC specs loader (POC-F02).

Sync note: `examples/index.json` and `examples/<template>/<id>.json` are plain repository data.
Every example starts as `status="candidate"` and is only promoted to `"gold"` by a human reviewer
after passing the spec checker and clicking through the rendered demo (POC-D6, POC-F15).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"
INDEX_PATH = EXAMPLES_DIR / "index.json"


def load_index(index_path: Path | None = None) -> list[dict[str, Any]]:
    """Load the examples index entries."""
    target = index_path or INDEX_PATH
    if not target.exists():
        return []
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Examples index {target} must be a JSON array.")
    return data


def load(
    template_key: str,
    status: str = "gold",
    *,
    index_path: Path | None = None,
    examples_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Return example specs for `template_key` whose index status matches `status` (default `'gold'`)."""
    base_dir = examples_dir or (index_path.parent if index_path is not None else EXAMPLES_DIR)
    entries = load_index(index_path)
    results: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("template") != template_key or entry.get("status") != status:
            continue
        rel_file = entry.get("file")
        if not isinstance(rel_file, str):
            continue
        spec_path = base_dir / rel_file
        spec_data: dict[str, Any] = json.loads(spec_path.read_text(encoding="utf-8"))
        results.append(spec_data)
    return results
