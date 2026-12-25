# ruff: noqa: E501
"""Feasibility report (PITCH-F05): content function and ReportLab renderer."""

import copy
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, Spacer, Table, TableStyle
from reportlab.platypus.tableofcontents import TableOfContents

from crowdraise.startups.artifacts import GenContext, get_spec
from crowdraise.startups.artifacts import pdf_common as pc
from crowdraise.startups.artifacts.generation import generate_slots

DIMENSIONS = (
    ("market", "Market"),
    ("solution", "Solution"),
    ("business_model", "Business model"),
    ("financials", "Financials"),
    ("legal", "Legal and regulatory"),
    ("team_operations", "Team and operations"),
)
GAP_NOTE = "Not provided by the founder."


def verdict_for(score: int) -> str:
    return "strong" if score >= 70 else "viable" if score >= 45 else "weak"


def _collect(node: Any, path: str, out: list[dict[str, str]]) -> None:
    if isinstance(node, dict):
        if node.get("gap") is True:
            out.append({"path": path, "kind": "data_gap", "text": str(node.get("note", GAP_NOTE))})
        elif node.get("label") == "Estimate":
            out.append({"path": path, "kind": "assumption", "text": str(node.get("text", ""))})
        else:
            for k, v in node.items():
                _collect(v, f"{path}.{k}" if path else k, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _collect(v, f"{path}[{i}]", out)


def top_risks(feas: dict[str, Any], n: int = 5) -> list[dict[str, Any]]:
    """The n highest-scoring feasibility risks (H=3, M=2, L=1 for likelihood times impact) with stable ids `r<position>`."""
    weight = {"L": 1, "M": 2, "H": 3}
    rows = [{"id": f"r{i}", **r} for i, r in enumerate(feas["risks"], 1)]
    rows.sort(key=lambda r: -weight[r["likelihood"]] * weight[r["impact"]])
    return rows[:n]


def facts_of(context: Any) -> dict[str, Any]:
    c = context.content
    return {
        "startup_name": c["identity"]["name"],
        "tagline": c["identity"]["tagline"],
        "funding_ask_minor": c["funding"]["ask_minor"],
        "currency": c["funding"]["currency"],
        "equity_pct": c["funding"]["equity_pct"],
        "team": [m["name"] for m in c["team"]],
    }


def _copy_founder_numbers(out: dict[str, Any], c: dict[str, Any]) -> None:
    """Numbers the founder gave are copied by code, like the facts and the use of funds.

    Live, the model described the founder's SAM and monthly price in the basis text yet left the values null, so
    the report and the deck showed "Not provided" for figures the founder had stated.
    """
    rows = out.get("market", {}).get("tam_sam_som")
    sizes = c.get("market") or {}
    if isinstance(rows, list):
        for row, key in zip(rows, ("tam", "sam", "som"), strict=False):
            given = sizes.get(key) or {}
            if isinstance(row, dict) and row.get("value_minor") is None and given.get("value_minor") is not None:
                row["value_minor"] = given["value_minor"]
                if given.get("basis"):
                    row["basis"] = f"Founder estimate: {given['basis']}"[:300]
    price = (out.get("business_model", {}).get("unit_economics") or {}).get("price")
    stream = next((s for s in (c.get("revenue_model") or {}).get("streams") or [] if s.get("price_minor")), None)
    if isinstance(price, dict) and price.get("value") is None and stream:
        unit = f" per {stream['unit']}" if stream.get("unit") else ""
        price.pop("gap", None)
        price.pop("note", None)
        price.update(value=stream["price_minor"], basis=f"Founder-stated {stream.get('name', 'price')}{unit}"[:200])


def feasibility_content(context: Any, ctx: GenContext) -> dict[str, Any]:
    spec = get_spec("feasibility")
    assert spec is not None  # noqa: S101
    out = copy.deepcopy(generate_slots(spec, context, ctx))
    c = context.content
    if not c["market"]["competitors"]:
        out["market"]["competitors"] = {"gap": True, "note": "The founder did not name any competitors."}
    _copy_founder_numbers(out, c)
    given = c["funding"]["use_of_funds"]
    if given:
        out["financials"]["use_of_funds"] = [{"item": u["item"], "pct": u["pct"]} for u in given]
    else:
        out["financials"]["assumptions"].append(
            {"text": "The use-of-funds split is an estimate; the founder gave none.", "label": "Estimate"}
        )
    scores = [int(out["scorecard"][k]["score"]) for k, _ in DIMENSIONS]
    score = round(sum(scores) / len(scores))
    out["computed"] = {"score": score, "verdict": verdict_for(score)}
    out["facts"] = facts_of(context)
    found: list[dict[str, str]] = []
    for key in (k for k in out if k not in ("computed", "facts")):
        _collect(out[key], key, found)
    seen = {f["path"] for f in found}
    found += [{"path": g, "kind": "data_gap", "text": GAP_NOTE} for g in c["data_gaps"] if g not in seen]
    out["assumptions_and_gaps"] = found
    return out


# ---- renderer ------------------------------------------------------------------------------------------------------


def _value(key: str, nb: Any) -> str:
    # A null value is a gap even when the model forgot to set `gap`; never render "None" or crash on it.
    if not isinstance(nb, dict) or nb.get("gap") or nb.get("value") is None:
        note = nb.get("note") if isinstance(nb, dict) else None
        return f"Data gap: {note or GAP_NOTE}"
    v = nb["value"]
    if key in ("price", "cac", "ltv"):
        return f"{pc.money(int(v))}"
    if key == "gross_margin":
        return f"{v}%"
    return f"{v} months" if key == "payback_months" else f"Month {v}"


def render_feasibility_pdf(content: dict[str, Any], context: Any, meta: dict[str, Any]) -> bytes:
    pc.scan_placeholders(content)
    facts = content["facts"]
    name = facts["startup_name"]
    W = 6.7 * inch

    def story() -> list[Any]:
        st = pc.styles()
        c = content
        out: list[Any] = [
            Spacer(1, 1.6 * inch),
            pc.P(name, st["title"]),
            pc.P(facts["tagline"], st["sub"]),
            pc.P("Feasibility report", st["h2"]),
        ]
        badge = Table(
            [[Paragraph(f"<b>{c['computed']['score']}</b> / 100 · {c['computed']['verdict'].title()}", st["h2"])]],
            colWidths=[3 * inch],
        )
        badge.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 1, pc.ACCENT),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        out += [badge, Spacer(1, 12), pc.P(f"Version {meta['version']} · {str(meta['generated_at'])[:10]}", st["body"])]
        out += [
            pc.P(
                "AI-generated by CrowdRaise from the founder's answers. Estimates are labelled. This is information, not investment advice.",
                st["small"],
            ),
            PageBreak(),
        ]
        toc = TableOfContents()
        toc.levelStyles = [st["body"]]
        out += [pc.P("Contents", st["h2"]), toc, PageBreak()]

        def h1(text: str) -> None:
            if text[:3] in ("3. ", "5. ", "7. ", "9. ") or text.startswith("11."):
                out.append(PageBreak())
            out.append(Paragraph(escape(text), st["h1"]))

        o = c["overview"]
        h1("1. Executive overview")
        out += [
            pc.P(o["summary"], st["body"]),
            pc.P(
                f"Funding ask: {pc.money(facts['funding_ask_minor'])} {facts['currency']} for {facts['equity_pct']}% equity. Team: {', '.join(facts['team'])}.",
                st["body"],
            ),
        ]
        out += [
            pc.P("Strengths", st["h2"]),
            *pc.bullets(o["strengths"], st),
            pc.P("Concerns", st["h2"]),
            *pc.bullets(o["concerns"], st),
        ]
        h1("2. Scorecard")
        rows = [
            ["Dimension", "Score", "Rationale"],
            *[[label, str(c["scorecard"][k]["score"]), c["scorecard"][k]["rationale"]] for k, label in DIMENSIONS],
        ]
        rows.append(
            [
                "Overall",
                f"{c['computed']['score']} ({c['computed']['verdict']})",
                "Equal-weight mean of the six scores, computed by CrowdRaise.",
            ]
        )
        out.append(pc.table(rows, [1.7 * inch, 1.0 * inch, 4.0 * inch], st))
        m = c["market"]
        h1("3. Market analysis")
        out += [pc.P(m["segment"], st["body"]), pc.P("Market size (founder estimates)", st["h2"])]
        out.append(
            pc.table(
                [
                    ["Measure", "Value", "Basis"],
                    *[
                        [
                            lab,
                            pc.money(r["value_minor"]) if r["value_minor"] is not None else "Not provided",
                            r["basis"],
                        ]
                        for lab, r in zip(("TAM", "SAM", "SOM"), m["tam_sam_som"], strict=False)
                    ],
                ],
                [1.0 * inch, 1.7 * inch, 4.0 * inch],
                st,
            )
        )
        out.append(pc.P("Competitors", st["h2"]))
        if isinstance(m["competitors"], dict):
            out.append(pc.P(f"Data gap: {m['competitors']['note']}", st["body"]))
        else:
            out.append(
                pc.table(
                    [
                        ["Name", "Offer", "Price", "Our difference"],
                        *[[r["name"], r["offer"], r["price"], r["our_difference"]] for r in m["competitors"]],
                    ],
                    [1.4 * inch, 2.0 * inch, 1.2 * inch, 2.1 * inch],
                    st,
                )
            )
        p = c["product"]
        h1("4. Product and technology")
        out += [
            pc.P(p["build_feasibility"], st["body"]),
            pc.P("Dependencies", st["h2"]),
            *pc.bullets(p["dependencies"] or ["None named"], st),
        ]
        b = c["business_model"]
        h1("5. Business model and unit economics")
        out += [*pc.bullets(b["revenue_streams"], st), Spacer(1, 4)]
        names = {
            "price": "Price per account per month",
            "cac": "Customer acquisition cost",
            "gross_margin": "Gross margin",
            "ltv": "Customer lifetime value",
            "payback_months": "CAC payback",
        }
        out.append(
            pc.table(
                [
                    ["Metric", "Value", "Basis"],
                    *[
                        [names[k], _value(k, v), "" if v.get("gap") or v.get("value") is None else v.get("basis") or ""]
                        for k, v in b["unit_economics"].items()
                    ],
                ],
                [2.2 * inch, 2.2 * inch, 2.3 * inch],
                st,
            )
        )
        f = c["financials"]
        h1("6. Financials")
        out.append(pc.P("Use of funds", st["h2"]))
        out.append(
            pc.table(
                [["Item", "Share"], *[[u["item"], f"{u['pct']}%"] for u in f["use_of_funds"]]],
                [4.2 * inch, 2.5 * inch],
                st,
            )
        )
        out.append(pc.P("Three-year projection (estimate)", st["h2"]))
        out.append(
            pc.table(
                [
                    ["Year", "Revenue", "Costs", "Net"],
                    *[
                        [
                            str(r["year"]),
                            pc.money(r["revenue_minor"]),
                            pc.money(r["costs_minor"]),
                            pc.money(r["net_minor"]),
                        ]
                        for r in f["projection"]
                    ],
                ],
                [1.0 * inch, 1.9 * inch, 1.9 * inch, 1.9 * inch],
                st,
            )
        )
        out += [pc.P("Assumptions", st["h2"]), *pc.bullets([f"Estimate: {a['text']}" for a in f["assumptions"]], st)]
        out.append(pc.P(f"Break-even: {_value('break_even', f['break_even_month'])}", st["body"]))
        h1("7. Legal and regulatory")
        out.append(
            _risk_table(
                [
                    ["Area", "Requirement", "Status", "Risk"],
                    *[[r["area"], r["requirement"], r["status"], r["risk"]] for r in c["legal"]["items"]],
                ],
                [1.2 * inch, 2.7 * inch, 1.7 * inch, 1.1 * inch],
                3,
                st,
            )
        )
        op = c["operations"]
        h1("8. Operations")
        out += [pc.P("Team gaps", st["h2"]), *pc.bullets(op["team_gaps"] or ["None named"], st)]
        out.append(
            pc.table(
                [["When", "Outcome"], *[[r["month"], r["outcome"]] for r in op["milestones"]]],
                [1.4 * inch, 5.3 * inch],
                st,
            )
        )
        h1("9. Risks")
        out.append(
            _risk_table(
                [
                    ["Risk", "Likelihood", "Impact", "Mitigation"],
                    *[[r["risk"], r["likelihood"], r["impact"], r["mitigation"]] for r in c["risks"]],
                ],
                [2.0 * inch, 0.95 * inch, 0.95 * inch, 2.8 * inch],
                (1, 2),
                st,
            )
        )
        sw = c["swot"]
        h1("10. SWOT")

        def cell(title: str, key: str) -> list[Any]:
            return [
                Paragraph(f"<b>{title}</b>", st["cell"]),
                *[Paragraph(escape("\u2022 " + x), st["cell"]) for x in sw[key]],
            ]

        grid = Table(
            [
                [cell("Strengths", "strengths"), cell("Weaknesses", "weaknesses")],
                [cell("Opportunities", "opportunities"), cell("Threats", "threats")],
            ],
            colWidths=[W / 2, W / 2],
        )
        grid.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, pc.LINE), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        out.append(grid)
        h1("11. Verdict and next steps")
        out += [
            pc.P(
                f"Overall score {c['computed']['score']} out of 100: {c['computed']['verdict']}. The score is computed from the six dimension scores and is information, not investment advice.",
                st["body"],
            )
        ]
        out += [Paragraph(escape(f"{i}. {s}"), st["body"]) for i, s in enumerate(c["next_steps"], 1)]
        h1("Appendix A. Assumptions and data gaps")
        gaps = c["assumptions_and_gaps"] or [{"path": "-", "kind": "none", "text": "None"}]
        out.append(
            pc.table(
                [
                    ["Where", "Type", "Detail"],
                    *[[g["path"], "Estimate" if g["kind"] == "assumption" else "Data gap", g["text"]] for g in gaps],
                ],
                [2.0 * inch, 0.9 * inch, 3.8 * inch],
                st,
            )
        )
        return out

    return pc.build(name, f"{name} feasibility report", story, two_pass=True)


def _risk_table(rows: list[list[str]], widths: list[float], coloured: Any, st: dict[str, Any]) -> Table:
    cols = (coloured,) if isinstance(coloured, int) else tuple(coloured)
    data: list[list[Any]] = [rows[0]]
    shades: list[tuple[int, int, Any]] = []
    for r, row in enumerate(rows[1:], 1):
        new: list[Any] = list(row)
        for col in cols:
            cellp, shade = pc.risk_cell(row[col], st)
            new[col] = cellp
            shades.append((col, r, shade))
        data.append(new)
    t = pc.table(data, widths, st)
    t.setStyle(TableStyle([("BACKGROUND", (col, r), (col, r), shade) for col, r, shade in shades]))
    return t
