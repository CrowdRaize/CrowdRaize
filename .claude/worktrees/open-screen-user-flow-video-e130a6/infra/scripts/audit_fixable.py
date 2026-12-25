"""PLAT-F03 security gate: fail on any known vulnerability that has a fixed version available.

Reads `pip-audit --format json` output on stdin. Vulnerabilities without a fix are listed as warnings only
(nothing can be upgraded yet); any vulnerability with a fix makes the script exit 1.

Usage (from an app directory):
    uv run pip-audit --format json --progress-spinner off | python3 ../../infra/scripts/audit_fixable.py
"""

import json
import sys
from typing import Any


def evaluate(report: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (fixable, unfixable) findings as printable lines."""
    fixable: list[str] = []
    unfixable: list[str] = []
    seen: set[tuple[str, str]] = set()
    for dependency in report.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            # pip-audit can list the same advisory more than once for one package.
            key = (dependency["name"], vuln["id"])
            if key in seen:
                continue
            seen.add(key)
            line = f"{dependency['name']} {dependency['version']}: {vuln['id']}"
            fixes = vuln.get("fix_versions") or []
            if fixes:
                fixable.append(f"{line} (fixed in {', '.join(fixes)})")
            else:
                unfixable.append(f"{line} (no fix available)")
    return fixable, unfixable


def main() -> int:
    report = json.load(sys.stdin)
    fixable, unfixable = evaluate(report)
    for line in unfixable:
        print(f"WARNING {line}")
    for line in fixable:
        print(f"FAIL    {line}")
    audited = len(report.get("dependencies", []))
    if fixable:
        print(f"{len(fixable)} fixable vulnerabilit{'y' if len(fixable) == 1 else 'ies'} in {audited} packages")
        return 1
    print(f"OK: no fixable vulnerabilities in {audited} packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
