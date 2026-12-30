"""The final review of a Deal Summary (NEGO-F13): deterministic invariants that can block confirmation, and an
advisory LLM pass. Shared data only: the summary and the shared messages."""

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import structlog
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from crowdraise.deals import required, term_service, terms
from crowdraise.deals.constants import FORBIDDEN_WORDING, RECOMMENDATION_PATTERNS
from crowdraise.deals.models import Deal, DealMessage, DealSummary, SenderKind
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
LLM_MESSAGES = 30
LLM_ATTEMPTS = 2
_PATTERNS = [re.compile(p, re.IGNORECASE) for p in RECOMMENDATION_PATTERNS]


def finding(
    rule_id: str,
    severity: str,
    message: str,
    term_keys: list[str] | None = None,
    *,
    source: str = "deterministic",
) -> dict[str, Any]:
    """One finding. Only deterministic `high` findings block confirmation; LLM findings never do."""
    deterministic = source == "deterministic"
    return {
        "id": rule_id,
        "source": source,
        "severity": severity,
        "message": message,
        "term_keys": term_keys or [],
        "blocking": deterministic and severity == "high",
        "ai_generated": not deterministic,
        "advisory_scope": "information_only",
    }


def sort_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Blocking first, then severity, then id."""
    return sorted(
        findings, key=lambda f: (not f.get("blocking"), SEVERITY_RANK.get(str(f.get("severity")), 3), f["id"])
    )


def _sum(rows: Any, field: str) -> int | None:
    try:
        return sum(int(row[field]) for row in rows)
    except (KeyError, TypeError, ValueError):
        return None


def deterministic(summary: DealSummary) -> list[dict[str, Any]]:
    """The ten deterministic rules (NEGO-R01..R10). No network, no model call."""
    t = summary.terms
    out: list[dict[str, Any]] = []
    instrument, mode = t.get("instrument"), t.get("funding_mode")
    amount = t.get("investment_amount")

    for key in required.required_keys(instrument, mode):  # R01
        members = list(required.members(key))
        if not any(m in t for m in members):
            names = " or ".join(terms.TERM_SPECS[m].label for m in members)
            out.append(finding("NEGO-R01", "high", f"A required term is missing from the summary: {names}.", members))

    phases = t.get("funding_phases")  # R02
    if mode == "phased":
        if not isinstance(phases, list) or len(phases) < 2:
            out.append(
                finding("NEGO-R02", "high", "Phased funding needs at least two funding phases.", ["funding_phases"])
            )
        elif amount is not None and _sum(phases, "amount") != int(amount):
            out.append(
                finding(
                    "NEGO-R02", "high", "The funding phases do not add up to the investment amount.", ["funding_phases"]
                )
            )
    elif mode == "lump_sum" and phases:
        out.append(
            finding(
                "NEGO-R02",
                "high",
                "A lump-sum deal cannot also list funding phases.",
                ["funding_mode", "funding_phases"],
            )
        )

    milestones = t.get("milestones")  # R03
    if isinstance(milestones, list) and amount is not None and _sum(milestones, "release_amount") != int(amount):
        out.append(
            finding(
                "NEGO-R03", "high", "The milestone releases do not add up to the investment amount.", ["milestones"]
            )
        )

    if "currency" in t and t["currency"] not in terms.SUPPORTED_CURRENCIES:  # R04
        out.append(finding("NEGO-R04", "high", "This currency is not supported.", ["currency"]))

    deal = Deal.objects.get(pk=summary.deal_id)  # R05
    allowed = set(
        term_service.allowed_keys(deal, instrument if isinstance(instrument, str) else None)["allowed_term_keys"]
    )
    for key in terms.TERM_KEYS:
        if key in t and key not in allowed:
            label = terms.TERM_SPECS[key].label
            out.append(
                finding(
                    "NEGO-R05",
                    "high",
                    f"{label} has no placeholder in the contract template. Remove it or negotiate it out.",
                    [key],
                )
            )

    if instrument == "equity" and amount and t.get("pre_money_valuation") and t.get("equity_pct"):  # R06
        implied = Decimal(int(amount)) * 100 / (Decimal(int(t["pre_money_valuation"])) + Decimal(int(amount)))
        if abs(implied - Decimal(str(t["equity_pct"]))) > Decimal("0.5"):
            out.append(
                finding(
                    "NEGO-R06",
                    "medium",
                    "The equity offered does not match the investment amount and the pre-money valuation.",
                    ["equity_pct", "investment_amount", "pre_money_valuation"],
                )
            )

    today = timezone.now().date().isoformat()  # R07
    dates = [(r.get("due_date"), "milestones") for r in (milestones or [])]
    dates += [(r.get("due_date"), "funding_phases") for r in (phases or [])]
    past = sorted({key for due, key in dates if due and due < today})
    if past:
        out.append(finding("NEGO-R07", "medium", "A due date is in the past.", past))
    first_funding = min((r["due_date"] for r in phases or [] if r.get("due_date")), default=None)
    if first_funding and any(r.get("due_date") and r["due_date"] < first_funding for r in milestones or []):
        out.append(
            finding(
                "NEGO-R07",
                "medium",
                "A milestone is due before the first funding date.",
                ["milestones", "funding_phases"],
            )
        )

    for conflict in summary.conflicts:  # R08
        key = conflict["term_key"]
        out.append(
            finding(
                f"NEGO-R08:{key}",
                "medium",
                f"The chat mentions a different value for {terms.TERM_SPECS[key].label} than the confirmed one.",
                [key],
            )
        )

    filled = sorted(k for k, v in summary.term_sources.items() if v == "ai_extracted")  # R09
    if filled:
        labels = ", ".join(terms.TERM_SPECS[k].label for k in filled)
        out.append(finding("NEGO-R09", "low", f"Filled from the chat, please check: {labels}.", filled))

    open_terms = [row["key"] for row in summary.unconfirmed_terms]  # R10
    if open_terms:
        out.append(
            finding("NEGO-R10", "low", "Some terms are not confirmed yet and are not part of this summary.", open_terms)
        )
    return sort_findings(out)


# --- the advisory LLM pass -----------------------------------------------------------------------------------


def start_llm(summary: DealSummary) -> None:
    """The async review hook: run the LLM pass after commit (the summary is already `pending`)."""
    from crowdraise.deals.tasks import review_llm

    review_llm.apply_async(args=(str(summary.pk),))


def _clean(raw: Any) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        text = str(item["message"])
        lowered = text.lower()
        if any(word in lowered for word in FORBIDDEN_WORDING) or any(p.search(text) for p in _PATTERNS):
            logger.info("deals.review_dropped", reason="recommendation_wording")
            continue
        kept.append(finding(f"NEGO-L{len(kept) + 1:02d}", item["severity"], text, item["term_keys"], source="llm"))
    return kept


def _ask(summary: DealSummary, known: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The LLM findings. Raises `DomainError` when the AI is unavailable or keeps answering outside the schema."""
    shared = DealMessage.objects.filter(
        deal_id=summary.deal_id,
        sender_kind__in=(SenderKind.FOUNDER, SenderKind.INVESTOR),
        moderation_hidden_at__isnull=True,
    ).order_by("-seq")[:LLM_MESSAGES]
    chat = [{"seq": m.seq, "sender": m.sender_kind, "body": m.body[:1000]} for m in reversed(list(shared))]
    blocks = [
        {"source": "summary_terms", "content": json.dumps(summary.terms)},
        {"source": "deterministic_findings", "content": json.dumps([f["message"] for f in known])},
        {"source": "deal_messages", "content": json.dumps(chat)},
    ]
    schema = json.loads((Path(settings.SCHEMAS_DIR) / "ai" / "deal_review_findings.v1.json").read_text())
    validator = jsonschema.Draft202012Validator(schema)
    for _ in range(LLM_ATTEMPTS):
        result = ai.structured(
            "deal_review", "deal_review", "v1", "ai/deal_review_findings.v1", user=None, input={}, data_blocks=blocks
        )
        try:
            validator.validate(result.output)
        except jsonschema.ValidationError:
            continue
        return _clean(result.output["findings"])
    raise DomainError("ai_invalid_output", "The review answered outside its schema.", 502)


def run_llm(summary_id: str) -> None:
    """Body of the `deals.review_llm` task."""
    from crowdraise.deals import summary as summary_service

    row = DealSummary.objects.filter(pk=summary_id).first()
    if row is None or row.review_status != DealSummary.ReviewStatus.PENDING:
        return
    added: list[dict[str, Any]] = []
    outcome = DealSummary.ReviewStatus.COMPLETE
    try:
        added = _ask(row, row.review_findings)
    except Exception as exc:
        # Advisory failures (including missing assets or a soft timeout) must not strand the summary.
        # Keep the error type for diagnosis, without logging exception text or party/model content.
        outcome = DealSummary.ReviewStatus.LLM_UNAVAILABLE
        logger.warning("deals.review_unavailable", summary_id=summary_id, error_type=type(exc).__name__)
    with transaction.atomic():
        locked = DealSummary.objects.select_for_update(no_key=True).select_related("deal").get(pk=summary_id)
        if locked.review_status != DealSummary.ReviewStatus.PENDING:
            return
        locked.review_findings = sort_findings([*locked.review_findings, *added])
        locked.review_status = outcome
        locked.save(update_fields=["review_findings", "review_status", "updated_at"])
        summary_service.publish(locked.deal, locked)


def expire_pending(summary: DealSummary, *, seconds: int = 120) -> bool:
    """Fail soft: a review still pending after `seconds` (worker down) becomes `llm_unavailable`. True when it did."""
    from crowdraise.deals import summary as summary_service

    if summary.review_status != DealSummary.ReviewStatus.PENDING:
        return False
    now = timezone.now()
    cutoff = now - dt.timedelta(seconds=seconds)
    if summary.created_at > cutoff:
        return False
    # A worker may have completed since this object was read. Never overwrite that result.
    changed = DealSummary.objects.filter(
        pk=summary.pk, review_status=DealSummary.ReviewStatus.PENDING, created_at__lte=cutoff
    ).update(review_status=DealSummary.ReviewStatus.LLM_UNAVAILABLE, updated_at=now)
    summary.refresh_from_db(fields=["review_status", "review_findings", "updated_at"])
    if changed:
        summary_service.publish(summary.deal, summary)
    return bool(changed)


def register() -> None:
    from crowdraise.deals import summary

    summary.register_review_hooks(deterministic, start_llm)
