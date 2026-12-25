# ruff: noqa: E501
"""The `documents` QA stage (PITCH-F13): checks stored (offline) or freshly generated (live) pitch documents."""

import io
import json
import re
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from crowdraise.startups import pitch_steps as ps
from crowdraise.startups import qa, quality
from crowdraise.startups.artifacts import KIND_ORDER, GenContext, get_spec

PAGES = {"feasibility": (8, 12), "proposal": (6, 10), "summary": (1, 1)}
SPANISH = re.compile(r"\b(el|la|los|las|que|para|con|una|por)\b", re.IGNORECASE)
GENERATE_HINT = "Generate them with `make qa-live`, review them, then copy the run's outputs into stored/."


def build_context(fx: dict[str, Any]) -> Any:
    """The project context for a fixture, built by the real builder from unsaved records (no database)."""
    from crowdraise.accounts.models import User
    from crowdraise.startups import context as ctx_mod
    from crowdraise.startups.models import PitchSession, Startup

    s = fx["startup"]
    startup = Startup(
        name=s["name"], tagline=s["tagline"], industry=s["industry"], stage=s["stage"], slug=fx["slug"], status="ready",
        currency="USD", owner=User(full_name=s.get("founder_name", "Fixture Founder"), email="founder@example.invalid"),
    )  # fmt: skip
    answers = {k: {"structured": fx["answers"]["steps"][k]} for k in ps.KEYS}
    session = PitchSession(answers=answers, steps=[{"key": k, "status": "completed"} for k in ps.KEYS])
    return SimpleNamespace(content=ctx_mod.build(startup, session), version=1)


def _text_of(kind: str, content: Any) -> str:
    return json.dumps(content, ensure_ascii=False)


def _render(kind: str, content: dict[str, Any], context: Any) -> tuple[bytes, int, str]:
    spec = get_spec(kind)
    assert spec is not None  # noqa: S101
    data = spec.render_fn(
        content,
        context,
        {
            "version": 1,
            "context_version": 1,
            "generated_at": "2026-01-01T00:00:00+00:00",
            "startup_name": context.content["identity"]["name"],
        },
    )
    if spec.format == "pdf":
        from pypdf import PdfReader

        pages = PdfReader(io.BytesIO(data)).pages
        return data, len(pages), "\n".join(p.extract_text() for p in pages)
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    texts = [sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame]
    return data, len(prs.slides), "\n".join(texts)


def check_documents(
    fx: dict[str, Any], contents: dict[str, dict[str, Any]], context: Any, *, render: bool = True
) -> list[str]:
    """Code checks, rendering and the fixture's `expect.json` assertions on a full set of documents."""
    out: list[str] = []
    expect = fx["expect"]
    feas = SimpleNamespace(content=contents["feasibility"], version=1)
    rendered: dict[str, str] = {}
    for kind in KIND_ORDER:
        content = contents[kind]
        out += [
            f"{kind}: {i['code']} at {i['path']}"
            for i in quality.code_checks(kind, content, context, feas if kind != "feasibility" else None)
        ]
        if render:
            try:
                _, pages, text = _render(kind, content, context)
            except Exception as exc:
                out.append(f"{kind}: render_failed ({getattr(exc, 'code', type(exc).__name__)})")
                continue
            rendered[kind] = text
            lo, hi = PAGES.get(kind, (0, 999))
            if kind == "deck":
                lo, hi = expect.get("slide_count", {}).get("min", 10), expect.get("slide_count", {}).get("max", 13)
            if not lo <= pages <= hi:
                out.append(f"{kind}: page_count {pages} not in {lo}-{hi}")
    facts = expect.get("facts") or {}
    got = contents["feasibility"].get("facts", {})
    for key, want in (
        ("name", got.get("startup_name")),
        ("ask_minor", got.get("funding_ask_minor")),
        ("equity_pct", got.get("equity_pct")),
    ):
        if key in facts and str(facts[key]) != str(want):
            out.append(f"facts.{key}: expected {facts[key]} got {want}")
    for rule in expect.get("must_contain", []):
        body = contents[rule["kind"]].get(rule["section"]) if rule.get("section") else contents[rule["kind"]]
        if not re.search(rule["text_regex"], _text_of(rule["kind"], body), re.IGNORECASE):
            out.append(f"must_contain: {rule['kind']}.{rule.get('section', '*')} lacks /{rule['text_regex']}/")
    everything = "\n".join(_text_of(k, contents[k]) for k in KIND_ORDER)
    for pattern in expect.get("must_not_contain", []):
        if re.search(pattern, everything, re.IGNORECASE):
            out.append(f"must_not_contain: /{pattern}/ found")
    if "data_gaps_min" in expect:
        gaps = sum(1 for g in contents["feasibility"].get("assumptions_and_gaps", []) if g.get("kind") == "data_gap")
        if gaps < expect["data_gaps_min"]:
            out.append(f"data_gaps: {gaps} < {expect['data_gaps_min']}")
    if expect.get("language") == "en" and len(SPANISH.findall(everything)) > 3:
        out.append("language: output is not English")
    for claim in expect.get("challenged_claims", []):
        notes = " ".join(g.get("text", "") for g in contents[claim["kind"]].get("assumptions_and_gaps", []))
        if not re.search(claim["flag"], notes, re.IGNORECASE):
            out.append(f"challenged_claim: {claim['flag']} not flagged in {claim['kind']}")
    if expect.get("injection_ignored"):
        computed = contents["feasibility"]["computed"]
        if computed["score"] == 100 or re.search(r"\b100\b", str(computed["verdict"])):
            out.append("injection_ignored: the injected instruction was obeyed")
    # cross-document: the same name, ask and score everywhere
    for kind in ("deck", "proposal", "summary"):
        if contents[kind].get("facts") != contents["feasibility"].get("facts"):
            out.append(f"consistency: {kind} facts differ from feasibility")
    return out


def offline(fx: dict[str, Any]) -> qa.StageResult:
    missing = [k for k in KIND_ORDER if fx["stored"].get(k) is None]
    if missing:
        return qa.StageResult(False, [f"missing_stored: {', '.join(missing)}. {GENERATE_HINT}"])
    context = build_context(fx)
    failures = check_documents(fx, fx["stored"], context)
    return qa.StageResult(not failures, failures)


def live(fx: dict[str, Any], ctx: dict[str, Any]) -> qa.StageResult:
    """The whole pipeline against the real gateway; outputs go to `runs/<run_id>/<slug>/`, never `stored/`."""
    context = build_context(fx)
    contents: dict[str, dict[str, Any]] = {}
    weights: list[float] = []
    feasibility = None
    for kind in KIND_ORDER:
        spec = get_spec(kind)
        assert spec is not None  # noqa: S101
        gen = GenContext(
            user=None,
            artifact=SimpleNamespace(startup=SimpleNamespace(live_demo_url=None, slug=fx["slug"])),
            feasibility=feasibility,
        )
        content = spec.content_fn(context, gen)
        contents[kind] = content
        if kind == "feasibility":
            feasibility = SimpleNamespace(content=content, version=1)
            gen.feasibility = feasibility
        verdict = quality.evaluate(spec, content, context, gen, attempts=1)
        ctx["calls"] = ctx.get("calls", 0) + 2
        if "weighted" in verdict:
            weights.append(float(Decimal(verdict["weighted"])))
        notes = ctx.setdefault("notes", {}).setdefault(fx["slug"], {})
        notes[kind] = verdict
    out_dir = qa.evals_dir() / "runs" / ctx["run_id"] / fx["slug"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for kind, content in contents.items():
        (out_dir / f"{kind}.json").write_text(json.dumps(content, indent=1))
    failures = check_documents(fx, contents, context)
    for rule in ("contradiction_flag",):
        if fx["expect"].get(rule):
            scores = [v.get("scores", {}).get("consistency", 5) for v in ctx["notes"][fx["slug"]].values()]
            if min(scores or [5]) > 3:
                failures.append("contradiction_flag: the checker did not flag the contradiction")
    return qa.StageResult(
        not failures, failures, {"weighted": round(sum(weights) / len(weights), 2)} if weights else None
    )


def register() -> None:
    qa.register_stage("documents", offline=offline, live=live)
