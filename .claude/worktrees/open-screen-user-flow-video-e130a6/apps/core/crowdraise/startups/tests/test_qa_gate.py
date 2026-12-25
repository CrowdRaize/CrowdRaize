# mypy: ignore-errors
# ruff: noqa: E501, S101
import json
import os
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from django.core.management import call_command
from django.core.management.base import CommandError

from crowdraise.audit.models import AuditLog
from crowdraise.startups import pitch_steps as ps
from crowdraise.startups import qa
from crowdraise.startups.models import QaRun
from crowdraise.startups.qa import documents

pytestmark = pytest.mark.django_db(transaction=True)
ROOT = Path(__file__).resolve().parents[5]
EVALS = ROOT / "apps" / "ai" / "evals"
COMPLETE = ("handyloop", "ledgerlite", "greenbrick")


@pytest.fixture
def evals(tmp_path, settings):  # type: ignore[no-untyped-def]
    target = tmp_path / "evals"
    shutil.copytree(EVALS, target, ignore=shutil.ignore_patterns("reports", "runs"))
    settings.EVALS_DIR = str(target)
    return target


def test_pitch_t81_fixtures_valid() -> None:
    folders = sorted((EVALS / "regression").iterdir())
    assert len(folders) == 12
    for folder in folders:
        for name in ("startup.json", "answers.json", "expect.json"):
            data = json.loads((folder / name).read_text())
            assert data["meta"]["fictional"] is True, (folder, name)
        answers = json.loads((folder / "answers.json").read_text())["steps"]
        assert all(ps.validate(k, answers[k]) == [] for k in ps.KEYS), folder
        text = "".join(p.read_text() for p in folder.rglob("*.json"))
        assert not re.search(r"[\w.]+@[\w.]+\.\w+", text) and not re.search(r"\b\d{2}-\d{7}\b", text), folder


def test_pitch_t82_offline_run(evals) -> None:  # type: ignore[no-untyped-def]
    # Exercise missing outputs in the temporary copy even after all live fixtures are approved.
    for folder in (evals / "regression").iterdir():
        if folder.name.split("-", 1)[1] not in COMPLETE:
            (folder / "stored" / "deck.json").unlink(missing_ok=True)
    report = qa.run("offline", stage="documents")
    by = {s["slug"]: s for s in report["startups"]}
    assert all(by[s]["passed"] for s in COMPLETE), {s: by[s]["failures"] for s in COMPLETE}
    missing = [s for s in by if s not in COMPLETE]
    assert len(missing) == 9 and all(
        "missing_stored" in by[s]["failures"][0] and "make qa-live" in by[s]["failures"][0] for s in missing
    )
    assert report["gate_passed"] is False


def test_pitch_t83_assertions_bite(evals) -> None:  # type: ignore[no-untyped-def]
    path = evals / "regression" / "01-handyloop" / "stored" / "feasibility.json"
    data = json.loads(path.read_text())
    data["facts"]["funding_ask_minor"] += 100
    path.write_text(json.dumps(data))
    failures = qa.run("offline", stage="documents", only="handyloop")["startups"][0]["failures"]
    assert any("facts_mismatch" in f or "consistency" in f for f in failures)
    expect = evals / "regression" / "02-ledgerlite" / "expect.json"
    e = json.loads(expect.read_text())
    e["must_contain"] = [{"kind": "feasibility", "section": "legal", "text_regex": "HIPAA"}]
    expect.write_text(json.dumps(e))
    assert any(
        "must_contain" in f for f in qa.run("offline", stage="documents", only="ledgerlite")["startups"][0]["failures"]
    )


@pytest.mark.parametrize(("base", "new", "ok"), [("4.5", "4.2", True), ("4.5", "4.19", False), ("4.0", "4.4", True)])
def test_pitch_t84_gate_arithmetic(evals, monkeypatch, base, new, ok) -> None:  # type: ignore[no-untyped-def]
    for folder in (evals / "regression").iterdir():
        (folder / "baseline").mkdir(exist_ok=True)
        (folder / "baseline" / "scores.json").write_text(json.dumps({"weighted": base}))
    for f in (evals / "regression").iterdir():
        if f.name.split("-", 1)[1] not in COMPLETE:
            shutil.rmtree(f)
    monkeypatch.setattr(documents, "live", lambda fx, ctx: qa.StageResult(True, [], {"weighted": float(new)}))
    qa.register_stage("documents", offline=documents.offline, live=documents.live)
    try:
        assert qa.run("live", stage="documents", ctx={"run_id": f"t84-{new}"})["gate_passed"] is ok
    finally:
        documents.register()


@pytest.mark.parametrize(
    ("provider", "key_name"),
    [("anthropic", "ANTHROPIC_API_KEY"), ("groq", "GROQ_API_KEY"), ("openai", "OPENAI_API_KEY")],
)
def test_pitch_t85_live_guard(monkeypatch, capsys, provider: str, key_name: str) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AI_LLM_PROVIDER", provider)
    monkeypatch.setenv(key_name, "")
    with pytest.raises(SystemExit) as exc:
        call_command("qa_run", mode="live")
    assert exc.value.code == 2
    assert key_name in capsys.readouterr().err


def test_pitch_t85_live_accepts_openai_key(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AI_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(
        qa,
        "run",
        lambda mode, **kwargs: {
            "run_id": "test",
            "startups": [],
            "mean_weighted": None,
            "baseline_mean": None,
            "delta": None,
            "gate_passed": True,
        },
    )
    call_command("qa_run", mode="live")


def test_pitch_t86_baseline_acceptance(evals) -> None:  # type: ignore[no-untyped-def]
    for rid, mode, passed in (("off", "offline", True), ("bad", "live", False), ("ok", "live", True)):
        QaRun.objects.create(
            run_id=rid,
            mode=mode,
            passed=passed,
            mean_weighted=Decimal("4.1"),
            report={"startups": [{"slug": "handyloop", "weighted": 4.1}]},
        )
    with pytest.raises(CommandError):  # no TTY and no flag
        call_command("qa_accept_baseline", "ok", accepted_by="Tester")
    for rid in ("off", "bad"):
        with pytest.raises(CommandError):
            call_command("qa_accept_baseline", rid, accepted_by="Tester", i_am_a_person=True)
    call_command("qa_accept_baseline", "ok", accepted_by="Tester", i_am_a_person=True)
    scores = json.loads((evals / "regression" / "01-handyloop" / "baseline" / "scores.json").read_text())
    assert scores["accepted_by"] == "Tester" and scores["run_id"] == "ok"
    audit = AuditLog.objects.get(action="qa.baseline_accepted")
    assert "Tester" not in str(audit.data) and audit.actor_id is None
    from config import urls

    assert "qa_accept_baseline" not in Path(urls.__file__).read_text()


def test_pitch_t87_stage_registry(evals) -> None:  # type: ignore[no-untyped-def]
    qa.register_stage("dummy", offline=lambda fx: qa.StageResult(True, notes=["ran"]))
    report = qa.run("offline", stage="dummy")
    assert report["stages"] == ["dummy"] and report["gate_passed"] is True
    assert qa.last_run().run_id == report["run_id"]  # type: ignore[union-attr]
    with pytest.raises(ValueError):  # noqa: PT011
        qa.run("offline", stage="nope")


def test_pitch_t88_ci_wiring() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    job = ci["jobs"]["qa-docs"]
    assert "secrets." not in json.dumps(job) and "qa_run --mode offline" in json.dumps(job)
    live = yaml.safe_load((ROOT / ".github" / "workflows" / "qa-live.yml").read_text())
    triggers = live.get("on") or live[True]
    assert {"workflow_dispatch", "schedule", "pull_request"} <= set(triggers)
    assert "apps/ai/prompts/**" in triggers["pull_request"]["paths"] and os.environ is not None
