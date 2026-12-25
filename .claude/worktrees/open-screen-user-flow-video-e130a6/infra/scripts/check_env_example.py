"""PLAT-F01 T07: check that every variable referenced in a compose file is listed in an env example file.

Usage: python3 infra/scripts/check_env_example.py infra/docker-compose.yml infra/.env.example
Exits 1 and lists the missing names if any referenced variable is not documented.
"""

import re
import sys
from pathlib import Path

# ${VAR}, ${VAR:-default}, ${VAR:?error}; "$$" escapes are not variable references.
REFERENCE = re.compile(r"(?<!\$)\$\{([A-Z_][A-Z0-9_]*)")
ASSIGNMENT = re.compile(r"^\s*([A-Z_][A-Z0-9_]*)=", re.MULTILINE)


def referenced(compose_text: str) -> set[str]:
    return set(REFERENCE.findall(compose_text))


def documented(env_text: str) -> set[str]:
    return set(ASSIGNMENT.findall(env_text))


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    compose_text = Path(argv[1]).read_text()
    env_text = Path(argv[2]).read_text()
    missing = sorted(referenced(compose_text) - documented(env_text))
    if missing:
        print(f"Missing from {argv[2]}: {', '.join(missing)}", file=sys.stderr)
        return 1
    print(f"OK: all {len(referenced(compose_text))} referenced variables are listed in {argv[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
