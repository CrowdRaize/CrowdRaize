"""Turns stored sources into the text that gets indexed (ADVS-F02)."""

from typing import Any

from crowdraise.startups.models import Artifact, ProjectContext

LABELS = {
    "feasibility": "Feasibility report",
    "deck": "Pitch deck",
    "proposal": "Proposal",
    "summary": "Executive summary",
}


def context_text(ctx: ProjectContext) -> str:
    return str(ctx.markdown)


def context_title(ctx: ProjectContext) -> str:
    return f"Project context v{ctx.version}"


def artifact_title(artifact: Artifact) -> str:
    return f"{LABELS.get(artifact.kind, artifact.kind)} v{artifact.version}"


def artifact_text(artifact: Artifact) -> str:
    content = artifact.content or {}
    facts = content.get("facts")
    currency = (facts.get("currency") if isinstance(facts, dict) else None) or "USD"
    lines: list[str] = []
    for key, value in content.items():
        if _empty(value):
            continue
        lines.append(f"## {_label(key)}")
        if key == "computed" and isinstance(value, dict) and value.get("score") is not None:
            lines.append(f"Overall score: {value['score']} ({value.get('verdict', '')})")
        else:
            _render(lines, _label(key), key, value, str(currency))
        lines.append("")
    return "\n".join(lines).strip()


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _label(key: str) -> str:
    return key.removesuffix("_minor").replace("_", " ").title()


def _scalar(key: str, value: Any, currency: str) -> str:
    if key.endswith("_minor") and isinstance(value, int):
        amount = f"{value / 100:,.2f}"
        return f"${amount}" if currency == "USD" else f"{amount} {currency}"
    return str(value)


def _render(lines: list[str], path: str, key: str, value: Any, currency: str) -> None:
    if isinstance(value, dict):
        for child, item in value.items():
            if _empty(item):
                continue
            if isinstance(item, dict | list):
                lines.append(f"{path} / {_label(child)}:")
                _render(lines, f"{path} / {_label(child)}", child, item, currency)
            else:
                lines.append(f"{path} / {_label(child)}: {_scalar(child, item, currency)}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                lines.append("; ".join(f"{k}: {_scalar(k, v, currency)}" for k, v in item.items() if not _empty(v)))
            elif not _empty(item):
                lines.append(f"- {_scalar(key, item, currency)}")
    else:
        lines.append(_scalar(key, value, currency))


def load(source_type: str, source_id: Any) -> tuple[str, str] | None:
    """(title, text) of a source Core owns, for re-reading it in a task. None when it is gone or not ours."""
    if source_type == "context":
        ctx = ProjectContext.objects.filter(pk=source_id).first()
        return (context_title(ctx), context_text(ctx)) if ctx else None
    if source_type == "artifact":
        artifact = Artifact.objects.filter(pk=source_id, status=Artifact.Status.READY).first()
        return (artifact_title(artifact), artifact_text(artifact)) if artifact else None
    return None
