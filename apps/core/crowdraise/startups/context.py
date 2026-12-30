"""Project context (PITCH-F03): assembled by code from the startup, the pitch answers and the founder row."""

import hashlib
import json
from typing import Any

from django.db import transaction

from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.platform.errors import DomainError
from crowdraise.startups import pitch_steps as ps
from crowdraise.startups.models import PitchSession, ProjectContext, Startup

SECTION_OF = {"funding_ask": "funding", "equity_offered": "funding", "revenue_model": "revenue_model"}
HASH_IGNORES = ("identity.state",)  # the lifecycle status alone must not create a new version


def _answers(session: PitchSession | None, startup: Startup) -> dict[str, dict[str, Any]]:
    session = session or PitchSession.objects.filter(startup=startup).first()
    missing = [
        k
        for k in ps.KEYS
        if session is None or not ((session.answers.get(k) or {}).get("structured") and _completed(session, k))
    ]
    if session is None or missing:
        raise DomainError("pitch_incomplete", "Finish all nine pitch steps first.", 409, {"missing_steps": missing})
    return {k: dict(session.answers[k]["structured"]) for k in ps.KEYS}


def _completed(session: PitchSession, key: str) -> bool:
    return any(s["key"] == key and s["status"] == "completed" for s in session.steps)


def _est(estimates: dict[str, Any], name: str) -> dict[str, Any]:
    value = estimates.get(f"{name}_minor")
    if value is None:
        return {"value_minor": None, "basis": None, "source": "data_gap"}
    return {"value_minor": value, "basis": estimates.get("basis"), "source": "founder"}


def build(startup: Startup, session: PitchSession | None = None) -> dict[str, Any]:
    a = _answers(session, startup)
    owner = startup.owner
    market, revenue, funding = a["market"], a["revenue_model"], a["funding_ask"]
    estimates = market.get("founder_estimates") or {}
    traction = {k: v for k, v in (revenue.get("traction") or {}).items() if v not in (None, [], "")}
    gaps: list[str] = []
    for key in ps.KEYS:
        section = SECTION_OF.get(key, key)
        gaps += [f"{section}.{g}" for g in a[key].get("gaps", [])]
    if not market.get("competitors"):
        gaps.append("market.competitors")
    if not traction:
        gaps.append("revenue_model.traction")
    if not funding.get("use_of_funds"):
        gaps.append("funding.use_of_funds")
    gaps += [f"market.{n}" for n in ("tam", "sam", "som") if estimates.get(f"{n}_minor") is None]
    team = a["team"]
    return {
        "identity": {
            "name": startup.name,
            "tagline": startup.tagline,
            "industry": startup.industry,
            "stage": startup.stage,
            "slug": startup.slug,
            "state": startup.status,
            "founder_name": owner.full_name,
        },
        "problem": {
            k: a["problem"].get(k, [] if k in ("current_workarounds", "evidence") else "")
            for k in ("statement", "who_has_it", "current_workarounds", "evidence")
        },
        "solution": {
            k: a["solution"].get(k, [] if k == "key_features" else "")
            for k in ("description", "key_features", "differentiation")
        },
        "target_users": {
            k: a["target_users"].get(k, [] if k == "segments" else "")
            for k in ("segments", "geography", "early_adopters")
        },
        "market": {
            "description": market.get("description", ""),
            "tam": _est(estimates, "tam"),
            "sam": _est(estimates, "sam"),
            "som": _est(estimates, "som"),
            "competitors": market.get("competitors") or [],
        },
        "revenue_model": {"streams": revenue.get("streams") or [], "traction": traction},
        "technology": {
            k: a["technology"].get(k, [] if k == "dependencies" else "")
            for k in ("stack_summary", "build_status", "dependencies")
        },
        "team": [{k: m.get(k, "") for k in ("name", "role", "background")} for m in team.get("members", [])],
        "funding": {
            "ask_minor": startup.funding_ask_minor
            if startup.funding_ask_minor is not None
            else funding["amount_minor"],
            "currency": startup.currency,
            "equity_pct": f"{startup.equity_offered_pct:.2f}"
            if startup.equity_offered_pct is not None
            else a["equity_offered"]["equity_pct"],
            "use_of_funds": funding.get("use_of_funds") or [],
        },
        "risks": [],
        "milestones_hint": [],
        "data_gaps": sorted(set(gaps)),
        "profile_excerpt": {"headline": None, "background": None, "startup_history": None},
    }


def canonical_hash(content: dict[str, Any]) -> str:
    stripped = json.loads(json.dumps(content))
    for path in HASH_IGNORES:
        section, field = path.split(".")
        stripped[section].pop(field, None)
    text = json.dumps(stripped, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _money(minor: int | None) -> str:
    return "not given" if minor is None else f"USD {minor / 100:,.2f}"


def bullets(items: list[Any]) -> list[str]:
    return [f"- {x}" for x in items] or ["- none given"]


def render_markdown(c: dict[str, Any]) -> str:
    i, m, f = c["identity"], c["market"], c["funding"]
    out = [
        f"# {i['name']}",
        "",
        i["tagline"],
        "",
        f"Industry: {i['industry']} | Stage: {i['stage']} | Founder: {i['founder_name']}",
        "",
    ]
    out += [
        "## Problem",
        c["problem"]["statement"],
        f"Who has it: {c['problem']['who_has_it']}",
        "",
        "Current workarounds:",
        *bullets(c["problem"]["current_workarounds"]),
        "",
        "Evidence:",
        *bullets(c["problem"]["evidence"]),
        "",
    ]
    out += [
        "## Solution",
        c["solution"]["description"],
        "",
        "Key features:",
        *bullets(c["solution"]["key_features"]),
        f"Differentiation: {c['solution']['differentiation']}",
        "",
    ]
    out += [
        "## Target users",
        *bullets([f"{s['name']}: {s['description']}" for s in c["target_users"]["segments"]]),
        f"Geography: {c['target_users']['geography']}",
        f"Early adopters: {c['target_users']['early_adopters']}",
        "",
    ]
    out += ["## Market", m["description"], ""]
    out += [f"- {n.upper()}: {_money(m[n]['value_minor'])} ({m[n]['source']})" for n in ("tam", "sam", "som")]
    out += [
        "",
        "| Competitor | Note | Price |",
        "|---|---|---|",
        *[f"| {x['name']} | {x['note']} | {x.get('price_text', '')} |" for x in m["competitors"]],
        "",
    ]
    out += [
        "## Revenue model",
        *bullets([f"{s['name']}: {s['pricing_text']}" for s in c["revenue_model"]["streams"]]),
        f"Traction: {json.dumps(c['revenue_model']['traction'], ensure_ascii=False)}",
        "",
    ]
    out += [
        "## Technology",
        c["technology"]["stack_summary"],
        f"Build status: {c['technology']['build_status']}",
        "Dependencies:",
        *bullets(c["technology"]["dependencies"]),
        "",
    ]
    out += ["## Team", *bullets([f"{t['name']} ({t['role']}): {t['background']}" for t in c["team"]]), ""]
    out += [
        "## Funding",
        f"Ask: {_money(f['ask_minor'])} {f['currency']} for {f['equity_pct']}% equity",
        "",
        "| Use of funds | Share |",
        "|---|---|",
        *[f"| {u['item']} | {u['pct']}% |" for u in f["use_of_funds"]],
        "",
    ]
    out += [
        "## Risks",
        *bullets(c["risks"]),
        "",
        "## Data gaps",
        *bullets(c["data_gaps"]),
        "",
        "AI-generated from the founder's answers.",
        "",
    ]
    return "\n".join(out)


def get_context(startup_id: Any, version: int | None = None) -> ProjectContext | None:
    qs = ProjectContext.objects.filter(startup_id=startup_id)
    return qs.filter(version=version).first() if version is not None else qs.order_by("-version").first()


def ensure_version(
    startup: Startup, *, actor: Any = None, session: PitchSession | None = None
) -> tuple[ProjectContext, bool]:
    with transaction.atomic():
        Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        content = build(startup, session)
        digest = canonical_hash(content)
        latest = get_context(startup.pk)
        if latest is not None and latest.source_hash == digest:
            return latest, False
        sess = session or PitchSession.objects.filter(startup=startup).first()
        last = None
        if sess is not None:
            last = next(
                (t for t in reversed(sess.transcript) if t.get("role") == "assistant" and t.get("ai_model")), None
            )
        row = ProjectContext.objects.create(
            startup=startup,
            version=(latest.version + 1) if latest else 1,
            content=content,
            markdown=render_markdown(content),
            source_hash=digest,
            ai_model=(last or {}).get("ai_model", ""),
            ai_prompt_version=(last or {}).get("ai_prompt_version", "pitch_turn@v1"),
            created_by=actor if getattr(actor, "pk", None) else None,
        )
        audit.record(
            actor=actor,
            action="context.versioned",
            target_type="startup",
            target_id=startup.pk,
            data={"version": row.version, "source_hash": digest},
        )
        events.emit(
            "context.versioned",
            {"startup_id": str(startup.pk), "version": row.version, "source_hash": digest},
            dedupe_key=f"context:{startup.pk}:{row.version}",
        )
        return row, True
