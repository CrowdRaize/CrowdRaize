"""Render investment contract drafts and PDFs from approved templates or structured clauses."""

import hashlib
import io
import json
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors, enums, styles
from reportlab.lib.pagesizes import letter
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

from crowdraise.accounts.models import User
from crowdraise.contracts import selectors
from crowdraise.contracts.constants import INSTRUMENT_LABELS
from crowdraise.contracts.models import Contract
from crowdraise.deals.terms import TERM_SPECS, US_STATE_NAMES
from crowdraise.files.models import Document
from crowdraise.legal.constants import LEGAL_DISCLAIMER
from crowdraise.legal.models import ContractVersion, ESignEnvelope
from crowdraise.legal.template_spec import TOKEN
from crowdraise.platform import money
from crowdraise.platform.errors import DomainError

DISCLAIMER = LEGAL_DISCLAIMER
REVIEWED_DISCLAIMER = (
    "Prepared from a counsel-approved template. Both parties should verify all deal-specific terms before execution."
)
MONEY = {"investment_amount", "pre_money_valuation", "valuation_cap"}
PARTY_FIELDS = {
    "founder_name",
    "investor_name",
    "startup_name",
    "platform_fee_investor_pct",
    "platform_fee_founder_pct",
}
TERM_FIELDS = set(TERM_SPECS) | {"term_end_date"}


def can_read(user: User, document: Document) -> bool:
    row: ContractVersion | ESignEnvelope | None
    if document.kind == "contract_pdf":
        row = ContractVersion.objects.filter(pdf_document=document).select_related("contract").first()
    else:
        row = ESignEnvelope.objects.filter(signed_document=document).select_related("contract").first()
    return row is not None and (
        selectors.party_of(user, row.contract) is not None or "contracts" in selectors.admin_areas(user)
    )


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_template(text: str) -> None:
    remainder = TOKEN.sub("", text)
    found = set(TOKEN.findall(text))
    if (
        "{{" in remainder
        or "}}" in remainder
        or "investment_amount" not in found
        or found - (TERM_FIELDS | PARTY_FIELDS)
    ):
        raise DomainError("template_invalid", "Use supported term placeholders including investment_amount.", 422)


def _format_milestones(items: list[dict[str, Any]], currency: str) -> str:
    parts = []
    for row in items:
        seq = row.get("seq", "")
        title = row.get("title", "Milestone")
        amt = row.get("release_amount")
        amt_s = money.format(amt, currency) if isinstance(amt, int) else str(amt)
        due = row.get("due_date", "")
        desc = f" — {row['description']}" if row.get("description") else ""
        parts.append(f"M{seq}: {title} ({amt_s}, due {due}){desc}")
    return "; ".join(parts)


def _format_phases(items: list[dict[str, Any]], currency: str) -> str:
    parts = []
    for row in items:
        seq = row.get("seq", "")
        amt = row.get("amount")
        amt_s = money.format(amt, currency) if isinstance(amt, int) else str(amt)
        due = row.get("due_date", "")
        parts.append(f"Phase {seq}: {amt_s} due {due}")
    return "; ".join(parts)


def _format(key: str, value: Any, currency: str) -> str:
    if key in MONEY and isinstance(value, int) and not isinstance(value, bool):
        return money.format(value, currency)
    if key == "liquidation_preference":
        return f"{value}x"
    if key.endswith("_pct"):
        return f"{value}%"
    if key == "governing_law" and isinstance(value, str) and value.upper() in US_STATE_NAMES:
        return f"{US_STATE_NAMES[value.upper()]} ({value.upper()})"
    if key == "milestones" and isinstance(value, list):
        return _format_milestones(value, currency)
    if key == "funding_phases" and isinstance(value, list):
        return _format_phases(value, currency)
    if key == "other_terms" and isinstance(value, list):
        return "; ".join(str(x) for x in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def signer_name(user: User) -> str:
    return user.full_name.strip() or user.email


def _schedules(terms: dict[str, Any], currency: str) -> dict[str, str]:
    """The payment and milestone rows, one per line, with every amount written by code."""
    phases = terms.get("funding_phases") or [{"seq": 1, "amount": terms.get("investment_amount")}]
    payments = [
        f"Payment {row['seq']}: {_format('investment_amount', row['amount'], currency)}, "
        f"due {row.get('due_date') or 'on funding'}"
        for row in phases
    ]
    steps = []
    for row in terms.get("milestones") or []:
        amount = _format("investment_amount", row.get("release_amount"), currency)
        due = row.get("due_date") or "approval"
        text = f"Milestone {row.get('seq')}: {row.get('title', '')}. Release {amount} on {due}."
        steps.append(f"{text} {row.get('description') or ''}".strip())
    return {
        "schedule.funding": "\n".join(payments),
        "schedule.milestones": "\n".join(steps) or "No milestones were agreed.",
    }


def render_text(
    contract: Contract, template: str, free_text: dict[str, str] | None = None, *, with_summary: bool = True
) -> str:
    """`free_text` is given for a structured template only, which its own validator has checked."""
    if free_text is None:
        validate_template(template)
    values = dict(contract.terms_snapshot)
    if free_text is not None:
        values.update(_schedules(contract.terms_snapshot, contract.currency))
        values.update({"contract_title": contract.title, **free_text})
    fees = values.get("fees", {})
    values.update(
        {
            "founder_name": signer_name(contract.founder),
            "investor_name": signer_name(contract.investor),
            "startup_name": contract.startup.name,
            "platform_fee_investor_pct": fees.get("investor_pct"),
            "platform_fee_founder_pct": fees.get("founder_pct"),
        }
    )
    unresolved = sorted(key for key in set(TOKEN.findall(template)) if values.get(key) is None)
    if unresolved:
        raise DomainError("missing_required_term", "Agreed terms are missing.", 422, {"terms": unresolved})

    def format_term(key: str) -> str:
        return _format(key, values[key], contract.currency).replace("{", "(").replace("}", ")")

    body = TOKEN.sub(lambda match: format_term(match[1]), template)
    if not with_summary:
        return body
    summary = [f"{spec.label}: {format_term(key)}" for key, spec in TERM_SPECS.items() if values.get(key) is not None]
    for key, label in (
        ("platform_fee_investor_pct", "Investor platform fee"),
        ("platform_fee_founder_pct", "Founder platform fee"),
    ):
        if values.get(key) is not None:
            summary.append(f"{label}: {format_term(key)}")
    return "\n".join([body, "", "Agreed terms", *summary])


def build_deterministic_clauses(
    contract: Contract,
    transcript: list[dict[str, Any]],
    *,
    exact_equity_pct: str | None = None,
) -> list[dict[str, Any]]:
    """Build complete, structured investment agreement clauses strictly from the FINAL agreed terms and transcript."""
    terms = dict(contract.terms_snapshot)
    currency = contract.currency or "USD"
    instrument_key = str(terms.get("instrument", "equity"))
    instrument_label = INSTRUMENT_LABELS.get(instrument_key, instrument_key.replace("_", " ").title())
    founder = signer_name(contract.founder)
    investor = signer_name(contract.investor)
    startup = contract.startup
    entity_name = startup.legal_entity_name or startup.name
    entity_state = startup.entity_state or terms.get("governing_law") or "DE"
    state_name = US_STATE_NAMES.get(str(entity_state).upper(), str(entity_state))

    amount_minor = terms.get("investment_amount")
    amount_str = money.format(amount_minor, currency) if isinstance(amount_minor, int) else str(amount_minor)
    equity_str = exact_equity_pct or (str(terms.get("equity_pct")) if terms.get("equity_pct") is not None else None)
    pre_money = terms.get("pre_money_valuation")
    pre_money_str = money.format(pre_money, currency) if isinstance(pre_money, int) else None

    clauses: list[dict[str, Any]] = [
        {
            "id": "parties-and-startup",
            "title": "1. Parties and Company",
            "category": "parties",
            "body": (
                f"This {instrument_label} Investment Agreement is entered into between {entity_name} "
                f"(operating as {startup.name}, a {startup.stage} {startup.industry.replace('_', ' ')} company, "
                f"represented by Founder {founder}) and Investor {investor}. "
                f"Both parties confirm that this agreement reflects the final mutually agreed terms of Deal #{str(contract.deal_id)[:8].upper()}."
            ),
        },
        {
            "id": "investment-amount",
            "title": "2. Investment Commitment and Instrument",
            "category": "investment",
            "body": (
                f"The Investor agrees to invest {amount_str} ({currency}) into {entity_name} via a {instrument_label} "
                f"instrument under a {str(terms.get('funding_mode', 'lump_sum')).replace('_', ' ')} funding structure."
            ),
        },
    ]

    if equity_str is not None:
        val_part = f" at an implied pre-money valuation of {pre_money_str}" if pre_money_str else ""
        clauses.append(
            {
                "id": "equity-allocation",
                "title": "3. Equity Allocation and Valuation",
                "category": "equity",
                "body": (
                    f"In exchange for the {amount_str} investment, {entity_name} shall issue equity representing "
                    f"{equity_str}% ownership to {investor}{val_part}. This allocation reflects the final agreed "
                    f"investment terms and supersedes all prior preliminary or rejected proposals."
                ),
            }
        )
    elif terms.get("valuation_cap") or terms.get("discount_pct") or terms.get("profit_share_pct"):
        parts = []
        if terms.get("valuation_cap"):
            parts.append(f"valuation cap of {_format('valuation_cap', terms['valuation_cap'], currency)}")
        if terms.get("discount_pct"):
            parts.append(f"conversion discount of {terms['discount_pct']}%")
        if terms.get("profit_share_pct"):
            parts.append(f"revenue/profit share of {terms['profit_share_pct']}%")
        clauses.append(
            {
                "id": "economic-terms",
                "title": "3. Economic and Conversion Terms",
                "category": "equity",
                "body": f"The {instrument_label} carries the following agreed economic terms: {', '.join(parts)}.",
            }
        )

    milestones = terms.get("milestones")
    if isinstance(milestones, list) and milestones:
        ms_text = _format_milestones(milestones, currency)
        clauses.append(
            {
                "id": "milestones-and-disbursement",
                "title": "4. Milestones and Fund Release Schedule",
                "category": "milestones",
                "body": (
                    f"Committed funds shall be tracked and released against the agreed milestone schedule: {ms_text}. "
                    f"Disbursements are subject to milestone verification and platform escrow release rules."
                ),
            }
        )

    gov_parts: list[str] = []
    if terms.get("board_seat") is not None:
        gov_parts.append(f"Board seat: {'granted' if terms['board_seat'] else 'not included'}")
    if terms.get("information_rights") is not None:
        gov_parts.append(
            f"Information rights: {'quarterly financial and operational updates' if terms['information_rights'] else 'standard platform updates only'}"
        )
    if terms.get("pro_rata_rights") is not None:
        gov_parts.append(f"Pro-rata follow-on rights: {'included' if terms['pro_rata_rights'] else 'not included'}")
    if terms.get("liquidation_preference") is not None:
        gov_parts.append(f"Liquidation preference: {terms['liquidation_preference']}x")
    if terms.get("vesting"):
        gov_parts.append(f"Founder vesting: {terms['vesting']}")
    if not gov_parts:
        gov_parts.append("Standard CrowdRaise investor reporting and milestone transparency obligations apply")
    clauses.append(
        {
            "id": "governance-rights",
            "title": "5. Governance, Reporting, and Investor Rights",
            "category": "governance",
            "body": ". ".join(gov_parts) + ".",
        }
    )

    # Incorporate negotiated points from other_terms and human conversation transcript
    negotiated_notes: list[str] = []
    if isinstance(terms.get("other_terms"), list):
        negotiated_notes.extend(str(item).strip() for item in terms["other_terms"] if str(item).strip())
    human_msgs = [m for m in transcript if m.get("sender") in ("founder", "investor") and m.get("body")]
    if human_msgs:
        recent_highlights = [f"{m['sender'].capitalize()}: \"{m['body'][:220].strip()}\"" for m in human_msgs[-4:]]
        negotiated_notes.append(
            f"Recorded negotiation context ({len(human_msgs)} messages archived on Deal #{str(contract.deal_id)[:8].upper()}): "
            + " | ".join(recent_highlights)
        )
    if negotiated_notes:
        clauses.append(
            {
                "id": "negotiated-conditions",
                "title": "6. Negotiated Conditions and Deal Room Context",
                "category": "negotiated",
                "body": "\n".join(negotiated_notes),
            }
        )

    fees = terms.get("fees") or {}
    cooling_days = int(terms.get("cooling_off_days", contract.cooling_off_days or 7))
    fee_line = ""
    if fees.get("investor_pct") or fees.get("founder_pct"):
        fee_line = (
            f" Applicable platform fees: Investor {fees.get('investor_pct', '0.00')}%, "
            f"Founder {fees.get('founder_pct', '0.00')}%."
        )
    clauses.append(
        {
            "id": "cooling-off-and-fees",
            "title": "7. Cooling-Off Period and Platform Fees",
            "category": "cooling_off",
            "body": (
                f"Following execution and funding, a cooling-off period of {cooling_days} calendar day(s) applies "
                f"before funds enter active milestone execution.{fee_line}"
            ),
        }
    )

    gov_law = str(terms.get("governing_law") or entity_state or "DE").upper()
    gov_law_label = US_STATE_NAMES.get(gov_law, state_name)
    clauses.append(
        {
            "id": "governing-law-and-notices",
            "title": "8. Governing Law, Amendments, and Draft Notice",
            "category": "legal",
            "body": (
                f"This agreement shall be governed by the laws of the State of {gov_law_label} ({gov_law}). "
                f"Any modification to these clauses prior to execution creates a new draft version and requires "
                f"renewed mutual approval from both {founder} and {investor}. "
                f"Notice: An AI-assisted or platform-generated draft is informational only and does not constitute "
                f"legal advice; both parties are encouraged to review with qualified legal counsel prior to signing."
            ),
        }
    )
    return clauses


def render_clauses_text(contract: Contract, clauses: list[dict[str, Any]], *, ai_generated: bool = True) -> str:
    """Render structured clauses + agreed terms summary into deterministic plain text for PDF generation."""
    header = (
        f"{contract.title}\n"
        f"Status: {'AI-Generated Informational Draft (Pending Mutual Approval / Legal Review)' if ai_generated else 'Agreement Draft'}\n"
    )
    sections = [header]
    for idx, clause in enumerate(clauses, start=1):
        title = str(clause.get("title", f"Clause {idx}")).strip()
        body = str(clause.get("body", "")).strip()
        sections.append(f"{title}\n{body}")
    terms = dict(contract.terms_snapshot)
    summary_lines = [
        f"{spec.label}: {_format(key, terms[key], contract.currency)}"
        for key, spec in TERM_SPECS.items()
        if terms.get(key) is not None
    ]
    fees = terms.get("fees") or {}
    if fees.get("investor_pct") is not None:
        summary_lines.append(f"Investor platform fee: {fees['investor_pct']}%")
    if fees.get("founder_pct") is not None:
        summary_lines.append(f"Founder platform fee: {fees['founder_pct']}%")
    sections.append("Agreed terms\n" + "\n".join(summary_lines))
    return "\n\n".join(sections)


def render_pdf(title: str, content: str, *, disclaimer: str = DISCLAIMER) -> bytes:
    output = io.BytesIO()
    sheet = styles.getSampleStyleSheet()
    sheet["Title"].alignment = enums.TA_LEFT
    tags = styles.ParagraphStyle("SigningTags", parent=sheet["BodyText"], textColor=colors.white)
    blocks = [Paragraph(escape(title), sheet["Title"]), Spacer(1, 10)]
    for line in content.splitlines():
        if line.strip():
            blocks.append(Paragraph(escape(line), sheet["BodyText"]))
            blocks.append(Spacer(1, 8))
    for index, party in enumerate(("Founder", "Investor"), start=1):
        blocks.append(
            KeepTogether(
                [
                    Paragraph(f"{party} signature and date", sheet["Heading3"]),
                    Paragraph(f"{{{{sign|{index}|*}}}}         {{{{date|{index}|*}}}}", tags),
                    Spacer(1, 12),
                ]
            )
        )

    def footer(canvas: Any, _document: Any) -> None:
        canvas.setFont("Helvetica", 7)
        canvas.drawString(36, 28, disclaimer)

    document = SimpleDocTemplate(output, pagesize=letter, invariant=1, title=title)
    document.build(blocks, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
