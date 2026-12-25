# ruff: noqa: E501
"""Executive summary (PITCH-F07): one US Letter page, text boxes measured before drawing."""

import json
import re
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import KeepTogether, Paragraph, Table, TableStyle

from crowdraise.startups.artifacts import ArtifactRenderError, GenContext, get_spec
from crowdraise.startups.artifacts import pdf_common as pc
from crowdraise.startups.artifacts.feasibility import _collect, facts_of
from crowdraise.startups.artifacts.generation import generate_slots
from crowdraise.startups.artifacts.templates import SlotError

MAX_WORDS = 450
CAPS = {
    "problem": 1.5,
    "solution": 1.5,
    "market": 2.0,
    "business_model": 1.2,
    "traction": 1.4,
    "team": 1.3,
    "ask": 2.0,
    "score": 1.0,
}  # inches per block


def _words(content: dict[str, Any]) -> int:
    def count(node: Any) -> int:
        if isinstance(node, str):
            return len(node.split())
        if isinstance(node, dict):
            return sum(count(v) for k, v in node.items() if k != "gap")
        if isinstance(node, list):
            return sum(count(v) for v in node)
        return 0

    return count({k: content[k] for k in ("problem", "solution", "market", "business_model", "traction", "team")})


def summary_content(context: Any, ctx: GenContext) -> dict[str, Any]:
    spec = get_spec("summary")
    assert spec is not None  # noqa: S101
    feas = ctx.feasibility.content

    def check_total(out: dict[str, Any]) -> list[SlotError]:
        return (
            [SlotError("$", "total_words", f"The page may hold at most {MAX_WORDS} words.")]
            if _words(out) > MAX_WORDS
            else []
        )

    out = generate_slots(
        spec,
        context,
        ctx,
        extra_blocks=[
            {
                "source": "feasibility",
                "content": json.dumps(
                    {k: feas[k] for k in ("overview", "market", "business_model") if k in feas}, sort_keys=True
                ),
            }
        ],
        extra_validate=check_total,
    )
    c = context.content
    out["shared"] = {
        "market_figures": feas["market"]["tam_sam_som"],
        "ask_minor": c["funding"]["ask_minor"],
        "equity_pct": c["funding"]["equity_pct"],
        "top_uses": sorted(
            c["funding"]["use_of_funds"] or feas["financials"]["use_of_funds"], key=lambda u: -float(u["pct"])
        )[:3],
        "team": [{"name": m["name"], "role": m["role"]} for m in c["team"][:3]],
        "state": None,
        "score": feas["computed"]["score"],
        "verdict": feas["computed"]["verdict"],
    }
    out["facts"] = facts_of(context)
    found: list[dict[str, str]] = []
    _collect(out["traction"], "traction", found)
    found.append({"path": "identity.state", "kind": "data_gap", "text": "The founder's state is not available."})
    out["assumptions_and_gaps"] = found
    out.setdefault("render_info", {"pages": None})
    return out


def _blocks(content: dict[str, Any], st: dict[str, Any]) -> dict[str, list[Any]]:
    c, sh, facts = content, content["shared"], content["facts"]
    cell, small, h = st["cell"], st["small"], st["h2"]

    def block(title: str, *parts: Any) -> list[Any]:
        return [Paragraph(escape(title), h), *parts]

    traction = c["traction"]
    traction_flow = (
        [Paragraph(escape(f"Data gap: {traction['note']}"), cell)]
        if isinstance(traction, dict)
        else [Paragraph(escape(f"• {t}"), cell) for t in traction]
    )
    figures = " | ".join(
        f"{lab} {pc.money(r['value_minor']) if r['value_minor'] is not None else 'n/a'}"
        for lab, r in zip(("TAM", "SAM", "SOM"), sh["market_figures"], strict=False)
    )
    uses = ", ".join(f"{u['item']} {u['pct']}%" for u in sh["top_uses"]) or "Not provided"
    badge = Paragraph(f"<b>{sh['score']}</b> / 100 · {sh['verdict'].title()}", st["h2"])
    return {
        "problem": block("Problem", Paragraph(escape(c["problem"]["text"]), cell)),
        "solution": block("Solution", Paragraph(escape(c["solution"]["text"]), cell)),
        "market": block("Market", Paragraph(escape(c["market"]["text"]), cell), Paragraph(escape(figures), small)),
        "business_model": block("Business model", Paragraph(escape(c["business_model"]["text"]), cell)),
        "traction": block("Traction", *traction_flow),
        "team": block(
            "Team",
            *[
                Paragraph(escape(f"{m['name']} ({m['role']}): {line}"), cell)
                for m, line in zip(sh["team"], c["team"], strict=False)
            ],
        ),
        "ask": block(
            "The ask",
            Paragraph(
                escape(f"{pc.money(facts['funding_ask_minor'])} {facts['currency']} for {facts['equity_pct']}% equity"),
                st["cellb"],
            ),
            Paragraph(escape(f"Use of funds: {uses}"), cell),
        ),
        "score": block(
            "Feasibility score", badge, Paragraph("Computed by CrowdRaise. Information, not investment advice.", small)
        ),
    }


def render_summary_pdf(content: dict[str, Any], context: Any, meta: dict[str, Any]) -> bytes:
    pc.scan_placeholders(content)
    facts = content["facts"]
    name = facts["startup_name"]
    col_w = 3.3 * inch

    def story() -> list[Any]:
        st = pc.styles()
        blocks = _blocks(content, st)
        for key, flow in blocks.items():
            height = sum(f.wrap(col_w - 12, 10_000)[1] for f in flow)
            if height > CAPS[key] * inch:
                raise ArtifactRenderError("text_overflow", {"box": key})
        left = [f for k in ("problem", "solution", "market", "business_model") for f in blocks[k]]
        right = [f for k in ("traction", "team", "ask", "score") for f in blocks[k]]
        grid = Table([[left, right]], colWidths=[col_w, col_w])
        grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEAFTER", (0, 0), (0, 0), 0.4, pc.LINE)]))
        head = [
            pc.P(name, st["title"]),
            pc.P(facts["tagline"], st["sub"]),
            pc.P(f"Industry: {context.content['identity']['industry']} · Stage: {context.content['identity']['stage']} · State: not provided (data gap)", st["small"]),
            pc.P("Executive summary · AI-generated by CrowdRaise. Estimates are labelled.", st["small"]),
        ]  # fmt: skip
        width, height = grid.wrap(7 * inch, 10_000)
        if sum(f.wrap(6.7 * inch, 10_000)[1] for f in head) + height > 8.9 * inch:
            raise ArtifactRenderError("text_overflow", {"box": "page"})
        return [*head, KeepTogether([grid])]

    buf = pc.build(name, f"{name} executive summary", story)
    pages = max(len(re.findall(rb"/Type\s*/Page(?![a-z])", buf)), 1)
    if pages > 2:
        raise ArtifactRenderError("summary_too_long", {"pages": pages})
    content["render_info"] = {"pages": pages}
    return buf


__all__ = ["colors", "render_summary_pdf", "summary_content"]
