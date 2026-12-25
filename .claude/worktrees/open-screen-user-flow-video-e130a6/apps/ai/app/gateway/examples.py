"""Gold examples for the artifact prompts. Only approved samples are ever shown; calibration data is never read here."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "prompts" / "examples"
LIMIT_CHARS = 6000


def select(kind: str, industry: str = "", stage: str = "", limit: int = 2) -> list[dict[str, object]]:
    folder = (ROOT / kind).resolve()
    if ROOT.resolve() not in folder.parents or "calibration" in folder.parts:
        raise ValueError("not an examples folder")
    found: list[tuple[int, str, dict[str, object]]] = []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text())
        if not data.get("approved_by"):
            continue
        score = int(data.get("industry") == industry) * 2 + int(data.get("stage") == stage)
        found.append((-score, path.name, data))
    found.sort(key=lambda t: (t[0], t[1]))
    return [d for _, _, d in found[:limit]]


def render(kind: str, industry: str = "", stage: str = "") -> str:
    chosen = select(kind, industry, stage)
    if not chosen:
        return ""
    blocks = [json.dumps(d["content"], sort_keys=True)[:LIMIT_CHARS] for d in chosen]
    body = "\n\n".join(f"Example {i + 1}:\n{b}" for i, b in enumerate(blocks))
    return (
        "## Gold examples\nThese show the expected quality, specificity and tone only. "
        "Never copy their facts, names or numbers into your answer.\n\n" + body
    )
