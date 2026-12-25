# mypy: disable-error-code="no-untyped-call"
# ruff: noqa: E501
"""Pitch deck (PITCH-F06): content assembly and python-pptx renderer."""

import copy
import io
import json
import math
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from crowdraise.startups.artifacts import ArtifactRenderError, GenContext, get_spec
from crowdraise.startups.artifacts.feasibility import facts_of
from crowdraise.startups.artifacts.generation import generate_slots
from crowdraise.startups.artifacts.pdf_common import money, scan_placeholders

ORDER = (
    "title",
    "problem",
    "solution",
    "product",
    "market",
    "business_model",
    "traction",
    "competition",
    "go_to_market",
    "team",
    "financials",
    "ask",
    "contact",
)
OPTIONAL = ("product", "traction", "competition")
INK, MUTED, ACCENT, SOFT = (
    RGBColor(0x1F, 0x29, 0x37),
    RGBColor(0x6B, 0x72, 0x80),
    RGBColor(0x1D, 0x4E, 0xD8),
    RGBColor(0xEF, 0xF6, 0xFF),
)
FONT = "Calibri"


def _code_notes(kind: str, name: str) -> str:
    if kind == "title":
        return (
            f"Welcome and thank you for your time. This deck introduces {name}, the problem we address, our solution and the funding we are raising. "
            "Every number in this deck is copied from our pitch record or from the feasibility report, so the documents always agree. Estimates are labelled as estimates throughout."
        )
    return (
        f"Thank you for reading. If you would like to discuss {name} further, use the contact details on this slide or open the full pitch page on CrowdRaise. "
        "The feasibility report contains the risks, assumptions and data gaps in detail, and we encourage every investor to read it before making any decision."
    )


def deck_content(context: Any, ctx: GenContext) -> dict[str, Any]:
    spec = get_spec("deck")
    assert spec is not None  # noqa: S101
    feas = ctx.feasibility.content
    out = generate_slots(
        spec,
        context,
        ctx,
        extra_blocks=[
            {
                "source": "feasibility",
                "content": json.dumps(
                    {
                        k: feas[k]
                        for k in ("overview", "scorecard", "market", "business_model", "financials", "risks", "swot")
                        if k in feas
                    },
                    sort_keys=True,
                ),
            }
        ],
    )
    c = context.content
    startup = ctx.artifact.startup
    by_kind = {s["kind"]: s for s in out["slides"]}
    facts = facts_of(context)
    slides: list[dict[str, Any]] = []
    for kind in ORDER:
        if kind == "title":
            slides.append(
                {
                    "kind": "title",
                    "headline": facts["startup_name"],
                    "bullets": [],
                    "notes": _code_notes("title", facts["startup_name"]),
                    "visual": {"kind": "title", "tagline": facts["tagline"]},
                }
            )
            continue
        if kind == "contact":
            slides.append(
                {
                    "kind": "contact",
                    "headline": "Let's talk",
                    "bullets": [],
                    "notes": _code_notes("contact", facts["startup_name"]),
                    "visual": {
                        "kind": "contact",
                        "email": getattr(ctx.user, "email", None),
                        "poc_url": startup.live_demo_url,
                    },
                }
            )
            continue
        model = by_kind.get(kind)
        if model is None or model.get("gap"):
            continue
        slide = {"kind": kind, "headline": model["headline"], "bullets": model["bullets"], "notes": model["notes"]}
        slide["visual"] = _visual(kind, model, c, feas, facts)
        if (
            kind in OPTIONAL
            and kind != "product"
            and not slide["visual"].get("rows")
            and not slide["visual"].get("metrics")
        ):
            continue
        slides.append(slide)
    return {"slides": slides, "facts": facts, "feasibility_version": ctx.feasibility.version}


def _visual(
    kind: str, m: dict[str, Any], c: dict[str, Any], feas: dict[str, Any], facts: dict[str, Any]
) -> dict[str, Any]:
    if kind == "problem":
        return {"kind": "big_stat", **m["big_stat"]}
    if kind == "solution":
        return {"kind": "steps", "steps": m["steps"]}
    if kind == "product":
        return {"kind": "feature_grid", "features": c["solution"]["key_features"][:6]}
    if kind == "market":
        return {
            "kind": "tam_sam_som",
            "rows": [
                {"label": lab, "value_minor": r["value_minor"], "basis": r["basis"]}
                for lab, r in zip(("TAM", "SAM", "SOM"), feas["market"]["tam_sam_som"], strict=False)
            ],
        }
    if kind == "business_model":
        return {
            "kind": "streams",
            "streams": feas["business_model"]["revenue_streams"],
            "unit_economics": feas["business_model"]["unit_economics"],
        }
    if kind == "traction":
        return {"kind": "metrics", "metrics": m.get("metrics") or []}
    if kind == "competition":
        return {"kind": "table", "rows": m.get("rows") or []}
    if kind == "go_to_market":
        return {"kind": "timeline", "channels": m["channels"]}
    if kind == "team":
        return {"kind": "people", "people": copy.deepcopy(c["team"][:4])}
    if kind == "financials":
        return {"kind": "bar_chart", "projection": feas["financials"]["projection"]}
    return {
        "kind": "ask",
        "ask_minor": facts["funding_ask_minor"],
        "currency": facts["currency"],
        "equity_pct": facts["equity_pct"],
        "use_of_funds": c["funding"]["use_of_funds"],
    }


# ---- renderer ------------------------------------------------------------------------------------------------------


class _Ctx:
    def __init__(self, slide: Any, number: int, kind: str) -> None:
        self.slide, self.number, self.kind = slide, number, kind


def _fit(c: _Ctx, text_lines: list[str], size: float, w: float, h: float, box: str) -> None:
    """Estimate wrapped height with an average glyph width of 0.5 em; text that cannot fit fails the render."""
    width_pt, height_pt = w * 72, h * 72
    lines = sum(max(1, math.ceil(len(t) * size * 0.5 / width_pt)) for t in text_lines)
    if lines * size * 1.2 > height_pt:
        raise ArtifactRenderError("text_overflow", {"slide": c.number, "box": box})


def _text(
    c: _Ctx,
    text: str | list[str],
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    size: float = 18,
    bold: bool = False,
    color: RGBColor = INK,
    align: Any = None,
    box: str = "body",
    bullet: bool = False,
) -> None:
    lines = [text] if isinstance(text, str) else list(text)
    _fit(c, [("• " + t) if bullet else t for t in lines], size, w, h, box)
    tb = c.slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(lines):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = ("• " + line) if bullet else line
        para.space_after = Pt(6)
        if align:
            para.alignment = align
        for run in para.runs:
            run.font.size, run.font.bold, run.font.name, run.font.color.rgb = Pt(size), bold, FONT, color


def _card(c: _Ctx, title: str, body: str, x: float, y: float, w: float, h: float, size: float = 14) -> None:
    shape = c.slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = SOFT
    shape.line.color.rgb = ACCENT
    _text(c, title, x + 0.1, y + 0.08, w - 0.2, 0.5, size=size + 2, bold=True, color=ACCENT, box="card_title")
    if body:
        _text(c, body, x + 0.1, y + 0.6, w - 0.2, h - 0.7, size=size, box="card_body")


TABLE_BOTTOM = 6.8  # inches; the footer starts at 6.95
TABLE_MIN_SIZE = 10


def _row_heights(rows: list[list[str]], w: float, size: float) -> list[float]:
    """Rows grow to fit wrapped cells (same 0.5 em glyph estimate as `_fit`) instead of being one line tall."""
    col_pt = w / len(rows[0]) * 72 - 10
    out = []
    for r in rows:
        lines = max(max(1, math.ceil(len(v) * size * 0.5 / col_pt)) for v in r)
        out.append(max(0.45, lines * size * 1.2 / 72 + 0.15))
    return out


def _table(c: _Ctx, rows: list[list[str]], x: float, y: float, w: float, size: float = 14) -> None:
    # A long founder-written cell (a competitor note) used to fail the whole deck; wrap it and shrink the font
    # down to TABLE_MIN_SIZE, and fail only if the table still runs into the footer.
    heights = _row_heights(rows, w, size)
    while y + sum(heights) > TABLE_BOTTOM and size > TABLE_MIN_SIZE:
        size -= 1
        heights = _row_heights(rows, w, size)
    if y + sum(heights) > TABLE_BOTTOM:
        raise ArtifactRenderError("text_overflow", {"slide": c.number, "box": "table"})
    shape = c.slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(sum(heights)))
    for i, h in enumerate(heights):
        shape.table.rows[i].height = Inches(h)
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = shape.table.cell(i, j)
            cell.text = val
            cell.text_frame.word_wrap = True
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size, run.font.name, run.font.bold = Pt(size), FONT, i == 0


def _chart(
    c: _Ctx,
    kind: Any,
    categories: list[str],
    series: dict[str, list[float]],
    x: float,
    y: float,
    w: float,
    h: float,
    legend: bool = True,
) -> None:
    data = CategoryChartData()
    data.categories = categories
    for name, vals in series.items():
        data.add_series(name, vals)
    chart = c.slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), data).chart
    chart.has_legend = legend
    if legend:
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
    chart.font.size = Pt(12)


def _visual_shapes(c: _Ctx, slide: dict[str, Any]) -> None:
    v, k = slide["visual"], slide["kind"]
    x0, y0, w0 = 7.0, 1.9, 5.8
    if k == "problem":
        _text(c, v["value"], x0, 2.4, w0, 1.4, size=40, bold=True, color=ACCENT, box="big_stat", align=PP_ALIGN.CENTER)
        _text(c, v["label"], x0, 4.2, w0, 1.0, size=18, color=MUTED, box="big_stat_label", align=PP_ALIGN.CENTER)
    elif k == "solution":
        for i, s in enumerate(v["steps"]):
            _card(c, f"{i + 1}", s, 0.7 + i * 4.1, 4.9, 3.8, 1.6, size=16)
    elif k == "product":
        for i, f in enumerate(v["features"]):
            _card(c, f"Feature {i + 1}", f, 7.0 + (i % 2) * 2.9, 1.8 + (i // 2) * 1.6, 2.7, 1.4, size=12)
    elif k == "market":
        for i, r in enumerate(v["rows"]):
            _card(
                c,
                r["label"],
                f"{money(r['value_minor']) if r['value_minor'] is not None else 'Not provided'}",
                x0,
                1.8 + i * 1.7,
                w0,
                1.5,
                size=16,
            )
    elif k == "business_model":
        _table(
            c,
            [
                ["Metric", "Value"],
                *[
                    [
                        n.replace("_", " ").title(),
                        "Data gap"
                        if (not isinstance(val, dict) or val.get("gap") or val.get("value") is None)
                        else str(val["value"]),
                    ]
                    for n, val in v["unit_economics"].items()
                ],
            ],
            x0,
            y0,
            w0,
            size=13,
        )
    elif k == "traction":
        for i, m in enumerate(v["metrics"]):
            _card(c, m["label"], m["value"], x0 + (i % 2) * 2.95, 1.8 + (i // 2) * 1.8, 2.8, 1.6, size=16)
    elif k == "competition":
        _table(c, [["Competitor", "Note"], *[[r["name"], r["note"]] for r in v["rows"]]], x0, y0, w0, size=14)
    elif k == "go_to_market":
        _table(c, [["Channel", "When"], *[[r["channel"], r["when"]] for r in v["channels"]]], x0, y0, w0, size=14)
    elif k == "team":
        for i, p in enumerate(v["people"]):
            _card(
                c,
                p["name"],
                f"{p['role']}: {p['background']}"[:140],
                x0 + (i % 2) * 2.95,
                1.8 + (i // 2) * 2.2,
                2.8,
                2.0,
                size=12,
            )
    elif k == "financials":
        pr = v["projection"]
        fields = ("revenue_minor", "costs_minor", "net_minor")
        if any(r.get(f) is None for r in pr for f in fields):
            # The feasibility model leaves a projection blank when the founder gave too little data.
            # Show the gap as a table instead of charting invented zeros.
            _table(
                c,
                [
                    ["Year", "Revenue", "Costs", "Net"],
                    *[[f"Year {r['year']}", *[money(r.get(f)) for f in fields]] for r in pr],
                ],
                x0,
                y0,
                w0,
                size=14,
            )
            return
        _chart(
            c,
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            [f"Year {r['year']}" for r in pr],
            {
                "Revenue ($)": [r["revenue_minor"] / 100 for r in pr],
                "Costs ($)": [r["costs_minor"] / 100 for r in pr],
                "Net ($)": [r["net_minor"] / 100 for r in pr],
            },
            6.8,
            1.7,
            6.0,
            4.8,
        )
    elif k == "ask":
        _text(
            c,
            f"{money(v['ask_minor'])} {v['currency']}",
            x0,
            1.9,
            w0,
            1.0,
            size=36,
            bold=True,
            color=ACCENT,
            box="ask_amount",
            align=PP_ALIGN.CENTER,
        )
        _text(
            c,
            f"for {v['equity_pct']}% equity",
            x0,
            2.9,
            w0,
            0.6,
            size=20,
            color=MUTED,
            box="ask_equity",
            align=PP_ALIGN.CENTER,
        )
        if v["use_of_funds"]:
            _chart(
                c,
                XL_CHART_TYPE.DOUGHNUT,
                [u["item"] for u in v["use_of_funds"]],
                {"Use of funds": [float(u["pct"]) for u in v["use_of_funds"]]},
                x0,
                3.5,
                w0,
                3.0,
            )


def render_deck_pptx(content: dict[str, Any], context: Any, meta: dict[str, Any]) -> bytes:
    scan_placeholders(content)
    name = content["facts"]["startup_name"]
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    for number, slide in enumerate(content["slides"], 1):
        s = prs.slides.add_slide(blank)
        c = _Ctx(s, number, slide["kind"])
        kind, v = slide["kind"], slide["visual"]
        if kind == "title":
            _text(c, name, 0.8, 2.4, 11.7, 1.3, size=48, bold=True, color=ACCENT, box="title")
            _text(c, v["tagline"], 0.8, 3.8, 11.7, 1.0, size=24, color=MUTED, box="tagline")
        elif kind == "contact":
            _text(c, "Let's talk", 0.8, 1.2, 11.7, 1.0, size=40, bold=True, color=ACCENT, box="headline")
            _text(
                c,
                [f"Email: {v['email']}", *([f"Live demo: {v['poc_url']}"] if v.get("poc_url") else [])],
                0.8,
                2.6,
                11.7,
                1.8,
                size=22,
                box="contact",
            )
        else:
            _text(c, slide["headline"], 0.6, 0.5, 12.1, 1.1, size=30, bold=True, color=ACCENT, box="headline")
            wide = kind in ("solution",)
            _text(
                c,
                slide["bullets"],
                0.6,
                1.8,
                12.1 if wide else 6.1,
                2.9 if wide else 4.8,
                size=18,
                box="bullets",
                bullet=True,
            )
            _visual_shapes(c, slide)
        s.notes_slide.notes_text_frame.text = slide["notes"]
        _text(c, f"AI-generated by CrowdRaise · {name}", 0.6, 6.95, 9.0, 0.4, size=11, color=MUTED, box="footer")
        _text(c, str(number), 12.0, 6.95, 0.8, 0.4, size=11, color=MUTED, box="number", align=PP_ALIGN.RIGHT)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
