# ruff: noqa: E501
"""QA gate (PITCH-F13): a stage registry, the report and gate computation, and the last-run lookup."""

import json
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings

from crowdraise.startups.models import QaRun

GATE_DROP = Decimal("0.3")


@dataclass
class StageResult:
    passed: bool
    failures: list[str] = field(default_factory=list)
    scores: dict[str, float] | None = None
    notes: list[str] = field(default_factory=list)


OfflineFn = Callable[[dict[str, Any]], StageResult]
LiveFn = Callable[[dict[str, Any], dict[str, Any]], StageResult]
_stages: dict[str, tuple[OfflineFn | None, LiveFn | None]] = {}


def register_stage(name: str, *, offline: OfflineFn | None = None, live: LiveFn | None = None) -> None:
    _stages[name] = (offline, live)


def stage_names() -> list[str]:
    return list(_stages)


def evals_dir() -> Path:
    return Path(settings.EVALS_DIR)


def fixture_dirs(only: str | None = None) -> list[Path]:
    root = evals_dir() / "regression"
    found = sorted(p for p in root.iterdir() if p.is_dir() and (p / "startup.json").exists()) if root.exists() else []
    return [p for p in found if only is None or p.name.split("-", 1)[-1] == only or p.name == only]


def load_fixture(path: Path) -> dict[str, Any]:
    def read(name: str) -> Any:
        f = path / name
        return json.loads(f.read_text()) if f.exists() else None

    stored = {k: read(f"stored/{k}.json") for k in ("feasibility", "deck", "proposal", "summary")}
    for content in stored.values():
        if content is not None:
            content.pop("meta", None)
    return {
        "dir": path, "slug": path.name.split("-", 1)[-1], "name": path.name, "startup": read("startup.json"),
        "answers": read("answers.json"), "expect": read("expect.json") or {}, "stored": stored,
        "baseline": read("baseline/scores.json"),
    }  # fmt: skip


def _commit() -> str:
    return os.environ.get("GITHUB_SHA", "")[:12]


def baseline_mean(fixtures: list[dict[str, Any]]) -> Decimal | None:
    values = [Decimal(str(f["baseline"]["weighted"])) for f in fixtures if f["baseline"]]
    return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.01")) if values else None


def run(
    mode: str, *, stage: str | None = None, only: str | None = None, ctx: dict[str, Any] | None = None
) -> dict[str, Any]:
    names = [stage] if stage else stage_names()
    unknown = [n for n in names if n not in _stages]
    if unknown:
        raise ValueError(f"Unknown stage {unknown[0]!r}. Registered: {', '.join(stage_names())}")
    fixtures = [load_fixture(p) for p in fixture_dirs(only)]
    startups: list[dict[str, Any]] = []
    for fx in fixtures:
        failures: list[str] = []
        notes: list[str] = []
        weights: list[float] = []
        for name in names:
            offline, live = _stages[name]
            fn = offline if mode == "offline" else live
            if fn is None:
                continue
            res = fn(fx) if mode == "offline" else fn(fx, ctx or {})  # type: ignore[call-arg]
            failures += [f"{name}: {f}" for f in res.failures]
            notes += res.notes
            if res.scores and "weighted" in res.scores:
                weights.append(res.scores["weighted"])
        weighted = round(sum(weights) / len(weights), 2) if weights else None
        startups.append(
            {"slug": fx["slug"], "passed": not failures, "failures": failures, "weighted": weighted, "notes": notes}
        )
    scored = [Decimal(str(s["weighted"])) for s in startups if s["weighted"] is not None]
    mean = (sum(scored, Decimal(0)) / len(scored)).quantize(Decimal("0.01")) if scored else None
    base = baseline_mean(fixtures) if mode == "live" else None
    delta = (mean - base).quantize(Decimal("0.01")) if mean is not None and base is not None else None
    ok = all(s["passed"] for s in startups) and bool(startups) and (delta is None or delta >= -GATE_DROP)
    run_id: str = str((ctx or {}).get("run_id") or uuid.uuid4().hex[:12])
    report: dict[str, Any] = {
        "run_id": run_id, "mode": mode, "stages": names, "startups": startups,
        "mean_weighted": float(mean) if mean is not None else None, "baseline_mean": float(base) if base is not None else None,
        "delta": float(delta) if delta is not None else None, "gate_passed": ok,
        "created_at": datetime.now(UTC).isoformat(),
    }  # fmt: skip
    out = evals_dir() / "reports"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{report['run_id']}.json").write_text(json.dumps(report, indent=1))
    QaRun.objects.create(
        run_id=report["run_id"],
        mode=mode,
        stage=",".join(names),
        mean_weighted=mean,
        passed=ok,
        report=report,
        commit_ref=_commit(),
    )
    return report


def last_run(mode: str | None = None) -> QaRun | None:
    rows = QaRun.objects.all()
    return (rows.filter(mode=mode) if mode else rows).first()
