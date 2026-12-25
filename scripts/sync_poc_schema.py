"""Sync canonical poc_spec.v1.json from packages/poc-spec to packages/schemas/poc/."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "packages" / "poc-spec" / "poc_spec" / "schema" / "poc_spec.v1.json"
TARGET = REPO_ROOT / "packages" / "schemas" / "poc" / "poc_spec.v1.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync or check poc_spec.v1.json copy in packages/schemas/poc/.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 if packages/schemas/poc/poc_spec.v1.json is missing or differs from canonical schema.",
    )
    args = parser.parse_args(argv)

    if not SOURCE.exists():
        print(f"ERROR: Canonical schema not found at {SOURCE}", file=sys.stderr)
        return 1

    src_bytes = SOURCE.read_bytes()

    if args.check:
        if not TARGET.exists():
            print(f"ERROR: Schema copy missing at {TARGET}. Run: python scripts/sync_poc_schema.py", file=sys.stderr)
            return 1
        if TARGET.read_bytes() != src_bytes:
            print(
                f"ERROR: {TARGET} differs from {SOURCE}. Run: python scripts/sync_poc_schema.py",
                file=sys.stderr,
            )
            return 1
        print("OK: poc_spec.v1.json is in sync.")
        return 0

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(src_bytes)
    print(f"Copied {SOURCE} -> {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
