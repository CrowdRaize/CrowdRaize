"""The impartial orchestrator's term extraction (NEGO-F09).

It reads only shared data: the founder/investor messages and the shared terms panel. This module imports nothing from
`positions` or `agent` (module rule 4). It never sets an agreement and never changes a term a human proposed.
"""

import json
from typing import Any

import redis
import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import Q

from crowdraise import events
from crowdraise.deals import messages, term_service, terms
from crowdraise.deals.models import Deal, DealMessage, DealStatus, SenderKind, Term
from crowdraise.platform import ai, rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

DEBOUNCE_SECONDS = 5
LOCK_SECONDS = 120
MAX_BATCH = 20
CONTEXT_MESSAGES = 5
MAX_BODY = 1_000
HUMANS = (SenderKind.FOUNDER, SenderKind.INVESTOR)

# What each key's value looks like, for the prompt. `FORMATS` is checked against the validators when the module is
# imported, so a rule change that makes an example invalid fails fast instead of silently misleading the model.
FORMATS: dict[str, tuple[str, Any]] = {
    "instrument": ("one of equity, safe, convertible_note, revenue_share", "equity"),
    "investment_amount": ("integer, USD cents", 50_000_000),
    "currency": ("USD", "USD"),
    "pre_money_valuation": ("integer, USD cents", 400_000_000_00),
    "equity_pct": ("percent as a number greater than 0 and up to 100, at most 2 decimals", 12.5),
    "valuation_cap": ("integer, USD cents", 800_000_000_00),
    "discount_pct": ("percent as a number, 0 up to but below 100", 20),
    "profit_share_pct": ("percent as a number greater than 0 and up to 100", 5),
    "funding_mode": ("lump_sum or phased", "phased"),
    "funding_phases": (
        "list of {seq (1, 2, ...), amount (USD cents), due_date YYYY-MM-DD}",
        [{"seq": 1, "amount": 10_000_000, "due_date": "2027-01-15"}],
    ),
    "milestones": (
        "list of {seq (1, 2, ...), title, description (optional), release_amount (USD cents), due_date YYYY-MM-DD}",
        [{"seq": 1, "title": "Beta launch", "release_amount": 10_000_000, "due_date": "2027-03-01"}],
    ),
    "distribution_frequency": ("monthly, quarterly or annually", "quarterly"),
    "distribution_ratio_pct": ("percent as a number greater than 0 and up to 100", 50),
    "board_seat": ("true or false", True),
    "information_rights": ("true or false", True),
    "pro_rata_rights": ("true or false", False),
    "liquidation_preference": ("multiple as a number from 0 up to 10, for example 1 for 1x", 1),
    "vesting": ("short text", "4 years with a 1 year cliff"),
    "cooling_off_days": ("integer from 0 to 60", 14),
    "governing_law": ("two-letter US state code", "DE"),
    "other_terms": ("list of short texts", ["Quarterly investor update call"]),
}
assert set(FORMATS) == set(terms.TERM_KEYS), "FORMATS must cover exactly the term catalogue"  # noqa: S101
for _key, (_hint, _example) in FORMATS.items():
    terms.validate_value(_key, _example)


class ExtractFailed(Exception):
    """The model call failed or answered unusably; the task retries and the pointer stays where it was."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _lock_key(deal_id: Any) -> str:
    return f"deals:extractlock:{deal_id}"


def _debounce_key(deal_id: Any) -> str:
    return f"deals:extract:{deal_id}"


def on_message(deal_id: str, sender_kind: str) -> None:
    """Handler body for `deal.message`: schedule one extraction per 5-second window."""
    from crowdraise.deals.tasks import extract_terms

    if sender_kind not in HUMANS:
        return
    if Deal.objects.filter(pk=deal_id, status=DealStatus.OPEN).exists() is False:
        return  # not open: skipped, and the pointer does not move (NEGO-A8)
    try:
        first = rt._redis().set(_debounce_key(deal_id), 1, nx=True, ex=DEBOUNCE_SECONDS)
    except (redis.RedisError, OSError):
        first = True  # no debounce, the per-deal lock still keeps one extraction at a time
    if first:
        extract_terms.apply_async(args=(deal_id,), countdown=DEBOUNCE_SECONDS)


def _body(message: DealMessage, new: bool) -> dict[str, Any]:
    return {"seq": message.seq, "sender": message.sender_kind, "body": message.body[:MAX_BODY], "new": new}


def _batch(deal: Deal) -> tuple[list[DealMessage], list[DealMessage]]:
    """`(new messages, context messages)`: up to 20 unseen shared messages and the 5 before them."""
    shared = DealMessage.objects.filter(deal=deal, sender_kind__in=HUMANS, moderation_hidden_at__isnull=True)
    new = list(shared.filter(seq__gt=deal.extracted_up_to_seq).order_by("seq")[:MAX_BATCH])
    if not new:
        return [], []
    before = shared.filter(seq__lt=new[0].seq).order_by("-seq")[:CONTEXT_MESSAGES]
    return new, list(before)[::-1]


def _offered_keys(deal: Deal) -> list[str]:
    """The keys the prompt may use. Before an instrument is chosen, the template filter would hide the instrument's own
    terms, so every instrument's keys are offered; `upsert_from_orchestrator` still enforces the real filter."""
    current = term_service.allowed_keys(deal)
    if current["instrument"] is not None or current["mode"] == "open":
        return list(current["allowed_term_keys"])
    keys: set[str] = set(current["allowed_term_keys"])
    for instrument in terms.INSTRUMENTS:
        keys |= set(term_service.allowed_keys(deal, instrument)["allowed_term_keys"])
    return terms.ordered(keys)


def _blocks(deal: Deal, new: list[DealMessage], context: list[DealMessage]) -> list[dict[str, str]]:
    rows = {t.key: t for t in Term.objects.filter(deal=deal)}
    allowed = _offered_keys(deal)
    chat = [_body(m, False) for m in context] + [_body(m, True) for m in new]
    current = [{"key": k, "value": rows[k].value, "state": rows[k].state} for k in terms.TERM_KEYS if k in rows]
    keys = [{"key": k, "label": terms.TERM_SPECS[k].label, "format": FORMATS[k][0]} for k in allowed]
    return [
        {"source": "deal_messages", "content": json.dumps(chat)},
        {"source": "current_terms", "content": json.dumps(current)},
        {"source": "allowed_keys", "content": json.dumps(keys)},
    ]


def _drop(deal_id: Any, key: Any, reason: str) -> None:
    logger.info("deals.extract_dropped", deal_id=str(deal_id), key=str(key), reason=reason)


def _candidates(deal: Deal, raw: Any) -> list[dict[str, Any]]:
    """The candidates worth applying: confident enough, one per key (the latest statement), in catalogue order."""
    chosen: dict[str, dict[str, Any]] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("term_key") not in terms.TERM_SPECS or "value" not in item:
            continue
        key = item["term_key"]
        confidence = item.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, int | float):
            _drop(deal.pk, key, "confidence")
            continue
        if confidence < float(settings.NEGO_EXTRACT_MIN_CONFIDENCE):
            _drop(deal.pk, key, "low_confidence")
            continue
        seq = item.get("source_seq")
        current = chosen.get(key)
        if current is None or (isinstance(seq, int) and seq >= int(current.get("source_seq") or 0)):
            chosen[key] = item
    return [chosen[k] for k in terms.TERM_KEYS if k in chosen]


def _mentions(raw: Any, batch_seqs: set[int]) -> dict[str, int]:
    """`key -> mentions` from human messages of this batch (a message counts a key once)."""
    counts: dict[str, int] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("seq") not in batch_seqs:
            continue
        for key in {k for k in item.get("term_keys") or [] if k in terms.TERM_SPECS}:
            counts[key] = counts.get(key, 0) + 1
    return counts


def _note(changed: list[str]) -> str:
    labels = ", ".join(terms.TERM_SPECS[key].label for key in changed)
    return (
        f"CrowdRaise noted these terms from your conversation: {labels}. "
        "Check the values in the terms panel, then agree or change them."
    )


def execute(deal_id: str) -> None:
    """Body of the `deals.extract_terms` task. Raises `ExtractFailed` for a failure worth retrying."""
    try:
        client = rt._redis()
        if not client.set(_lock_key(deal_id), 1, nx=True, ex=LOCK_SECONDS):
            return
    except (redis.RedisError, OSError):
        client = None  # no lock available: carry on, the row lock below still orders the writes
    try:
        _run(deal_id)
    finally:
        if client is not None:
            try:
                client.delete(_lock_key(deal_id))
            except (redis.RedisError, OSError):
                logger.warning("deals.extract_unlock_failed", deal_id=deal_id)


def _run(deal_id: str) -> None:
    deal = Deal.objects.select_related("startup").filter(pk=deal_id).first()
    if deal is None or deal.status != DealStatus.OPEN:
        return
    new, context = _batch(deal)
    if not new:
        return
    try:
        result = ai.structured(
            "orchestrator_extract",
            "orchestrator_extract",
            "v1",
            "ai/term_candidates.v1",
            user=None,
            input={},
            data_blocks=_blocks(deal, new, context),
        )
    except DomainError as exc:
        logger.warning("deals.extract_failed", deal_id=deal_id, code=exc.code)
        raise ExtractFailed(exc.code) from None
    output = result.output if isinstance(result.output, dict) else None
    if output is None:
        logger.warning("deals.extract_failed", deal_id=deal_id, code="ai_invalid_output")
        raise ExtractFailed("ai_invalid_output")
    candidates = _candidates(deal, output.get("candidates"))
    mentions = _mentions(output.get("mentions"), {m.seq for m in new})
    pointer = new[-1].seq
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if locked.status != DealStatus.OPEN:
            return  # the deal moved on while the model was working: nothing is applied, the pointer stays
        changed: list[str] = []
        for item in candidates:
            try:
                outcome = term_service.upsert_from_orchestrator(locked, key=item["term_key"], value=item["value"])
            except DomainError as exc:
                _drop(deal.pk, item["term_key"], "invalid" if exc.code == "term_invalid" else exc.code)
                continue
            if outcome is not None:
                changed.append(item["term_key"])
        counted = term_service.count_mentions(locked, mentions)
        if counted:
            events.emit(
                "deal.terms_discussed",
                {"deal_id": str(deal.pk), "term_keys": counted},
                dedupe_key=f"deal.terms_discussed:{deal.pk}:{pointer}",
            )
        if changed:
            messages.post_system_message(
                locked,
                _note(terms.ordered(set(changed))),
                {"kind": "terms_extracted", "term_keys": terms.ordered(set(changed))},
                kind=SenderKind.ORCHESTRATOR,
            )
        Deal.objects.filter(pk=deal.pk).update(extracted_up_to_seq=pointer)
    if DealMessage.objects.filter(
        Q(deal=deal, sender_kind__in=HUMANS, moderation_hidden_at__isnull=True, seq__gt=pointer)
    ).exists():
        from crowdraise.deals.tasks import extract_terms

        extract_terms.apply_async(args=(deal_id,), countdown=DEBOUNCE_SECONDS)
