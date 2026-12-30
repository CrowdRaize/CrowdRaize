"""The Deal Summary (NEGO-F12): the confirmed terms, a flagged AI fill of missing optional fields, exact platform
fees, and a version both parties confirm. Shared data only: positions and agent outputs never enter it or its prompt."""

import datetime as dt
import hashlib
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.deals import messages, required, review, services, status, term_service, terms
from crowdraise.deals.extract import FORMATS
from crowdraise.deals.messages import iso
from crowdraise.deals.models import Deal, DealMessage, DealStatus, DealSummary, Party, SenderKind, Term, TermState
from crowdraise.notifications import notify
from crowdraise.platform import ai, money, rt, settings_service
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import VersionConflict

logger = structlog.get_logger(__name__)

S = DealSummary
MAX_PER_DAY = 10
MAX_PROMPT_CHARS = 60_000
MAX_ATTEMPTS = 3
DeterministicReview = Callable[[DealSummary], list[dict[str, Any]]]
AsyncReview = Callable[[DealSummary], None]
_deterministic: list[DeterministicReview] = []
_async: list[AsyncReview] = []


def register_review_hooks(deterministic_fn: DeterministicReview, async_fn: AsyncReview) -> None:
    """NEGO-F13 registers its two review steps. `deterministic_fn(summary)` returns findings and runs inside creation;
    `async_fn(summary)` runs after commit and is responsible for finishing `review_status`."""
    if deterministic_fn not in _deterministic:
        _deterministic.append(deterministic_fn)
    if async_fn not in _async:
        _async.append(async_fn)


# --- reading ---------------------------------------------------------------------------------------------


def latest(deal: Deal) -> DealSummary | None:
    return DealSummary.objects.filter(deal=deal).order_by("-version").first()


def confirmed_summary(deal: Deal) -> DealSummary | None:
    return DealSummary.objects.filter(deal=deal, status=S.Status.CONFIRMED).order_by("-version").first()


def summary_for(deal: Deal, version: int | None = None) -> DealSummary:
    row = latest(deal) if version is None else DealSummary.objects.filter(deal=deal, version=version).first()
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    # Polling must recover an abandoned review too; the UI can disable confirmation while pending.
    review.expire_pending(row)
    return row


def shape(summary: DealSummary, party: str | None) -> dict[str, Any]:
    filled = sorted(k for k, v in summary.term_sources.items() if v == "ai_extracted")
    return {
        "id": str(summary.pk),
        "deal_id": str(summary.deal_id),
        "version": summary.version,
        "status": summary.status,
        "terms": summary.terms,
        "term_sources": summary.term_sources,
        "unconfirmed_terms": summary.unconfirmed_terms,
        "conflicts": summary.conflicts,
        "fees": summary.fees,
        "fee_rates": summary.fee_rates,
        "founder_confirmed": summary.founder_confirmed_at is not None,
        "investor_confirmed": summary.investor_confirmed_at is not None,
        "my_confirmed": bool(party and getattr(summary, f"{party}_confirmed_at") is not None),
        "review_status": summary.review_status,
        "review_findings": review.sort_findings(summary.review_findings),
        "ai_generated": bool(filled),
        "ai_filled_keys": filled,
        "created_by_party": summary.created_by_party,
        "superseded_reason": summary.superseded_reason,
        "created_at": iso(summary.created_at),
    }


def publish(deal: Deal, summary: DealSummary) -> None:
    rt.publish(
        f"room:{deal.pk}",
        "summary.updated",
        {"version": summary.version, "status": summary.status, "review_status": summary.review_status},
    )


# --- creating --------------------------------------------------------------------------------------------


def _source_hash(confirmed: dict[str, Term]) -> str:
    canonical = json.dumps({k: {"value": t.value, "version": t.version} for k, t in confirmed.items()}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _confirmed(deal: Deal) -> tuple[dict[str, Term], dict[str, Term]]:
    rows = {t.key: t for t in Term.objects.filter(deal=deal)}
    return {k: t for k, t in rows.items() if t.state == TermState.CONFIRMED}, rows


def _check_required(rows: dict[str, Term]) -> None:
    instrument = rows["instrument"].value if "instrument" in rows else None
    funding_mode = rows["funding_mode"].value if "funding_mode" in rows else None
    missing: list[str] = []
    unconfirmed: list[str] = []
    for key in required.required_keys(instrument, funding_mode):
        present = [rows[m] for m in required.members(key) if m in rows]
        if not present:
            missing.append(key)
        elif not any(t.state == TermState.CONFIRMED for t in present):
            unconfirmed.append(key)
    if missing or unconfirmed:
        raise DomainError(
            "summary_invalid",
            "Confirm every required term before finalising the deal.",
            422,
            {"missing_required": missing, "unconfirmed_required": unconfirmed},
        )


def _ai_fill(deal: Deal, confirmed: dict[str, Term], rows: dict[str, Term]) -> tuple[list[dict[str, Any]], bool]:
    """The validated extracted fields and whether the fill ran. Failure of the AI skips the fill, never the summary."""
    allowed = term_service.allowed_keys(deal)["allowed_term_keys"]
    unconfirmed_present = {k for k in rows if k not in confirmed}
    wanted = [k for k in allowed if k not in unconfirmed_present]
    shared = DealMessage.objects.filter(
        deal=deal, sender_kind__in=(SenderKind.FOUNDER, SenderKind.INVESTOR), moderation_hidden_at__isnull=True
    ).order_by("-seq")
    chat: list[dict[str, Any]] = []
    used = 0
    for message in shared.iterator():
        used += len(message.body)
        if used > MAX_PROMPT_CHARS:
            break
        chat.append({"seq": message.seq, "sender": message.sender_kind, "body": message.body})
    blocks = [
        {"source": "deal_messages", "content": json.dumps(chat)},
        {"source": "confirmed_terms", "content": json.dumps({k: t.value for k, t in confirmed.items()})},
        {
            "source": "wanted_keys",
            "content": json.dumps([{"key": k, "format": FORMATS[k][0]} for k in wanted]),
        },
    ]
    try:
        result = ai.structured(
            "deal_summary_extract",
            "deal_summary_extract",
            "v1",
            "ai/deal_summary_extraction.v1",
            user=None,
            input={},
            data_blocks=blocks,
        )
    except DomainError as exc:
        logger.warning("deals.summary_fill_skipped", deal_id=str(deal.pk), code=exc.code)
        return [], False
    output = result.output if isinstance(result.output, dict) else {}
    fields: list[dict[str, Any]] = []
    for item in output.get("fields") or []:
        key = item.get("term_key") if isinstance(item, dict) else None
        if not isinstance(item, dict) or not isinstance(key, str) or key not in wanted or "value" not in item:
            continue
        try:
            fields.append({"key": key, "value": terms.validate_value(key, item["value"])})
        except DomainError:
            logger.info("deals.summary_fill_dropped", deal_id=str(deal.pk), key=str(key))
    return fields, True


def compute_fees(values: dict[str, Any], investor_pct: Decimal, founder_pct: Decimal) -> dict[str, Any] | None:
    """Exact fees (half-up per payment and per release; NEGO-A13). None when the needed terms are missing."""
    currency = values.get("currency") or "USD"
    if values.get("funding_mode") == "phased" and values.get("funding_phases"):
        raw = [(p["seq"], p["due_date"], int(p["amount"])) for p in values["funding_phases"]]
    elif values.get("investment_amount") is not None:
        raw = [(1, None, int(values["investment_amount"]))]
    else:
        return None
    if not values.get("milestones"):
        return None
    payments = []
    for seq, due, amount in raw:
        fee = money.percent_of(amount, investor_pct)
        payments.append(
            {
                "seq": seq,
                "due_date": due,
                "amount_minor": amount,
                "investor_fee_minor": fee,
                "total_minor": amount + fee,
            }
        )
    releases = []
    for m in values["milestones"]:
        amount = int(m["release_amount"])
        fee = money.percent_of(amount, founder_pct)
        releases.append(
            {
                "seq": m["seq"],
                "title": m["title"],
                "due_date": m["due_date"],
                "release_amount_minor": amount,
                "founder_fee_minor": fee,
                "net_minor": amount - fee,
            }
        )
    return {
        "currency": currency,
        "investor_fee_pct": f"{investor_pct:.2f}",
        "founder_fee_pct": f"{founder_pct:.2f}",
        "payments": payments,
        "releases": releases,
        "totals": {
            "investor_fee_minor": sum(p["investor_fee_minor"] for p in payments),
            "investor_total_payable_minor": sum(p["total_minor"] for p in payments),
            "founder_fee_minor": sum(r["founder_fee_minor"] for r in releases),
            "founder_net_total_minor": sum(r["net_minor"] for r in releases),
        },
    }


def _day_start() -> dt.datetime:
    return timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)


def create(user: User, deal: Deal) -> tuple[DealSummary, bool, str]:
    """Finalise the deal. Returns `(summary, created, ai_fill)` where `ai_fill` is `ran`, `skipped` or `not_needed`."""
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    for _ in range(MAX_ATTEMPTS):
        fresh = Deal.objects.get(pk=deal.pk)
        if fresh.status not in (DealStatus.OPEN, DealStatus.SUMMARY_PENDING):
            raise DomainError("deal_locked", "This deal can no longer be finalised.", 409, {"status": fresh.status})
        confirmed, rows = _confirmed(fresh)
        digest = _source_hash(confirmed)
        draft = DealSummary.objects.filter(deal=fresh, status=S.Status.DRAFT).first()
        if draft is not None and draft.source_hash == digest:
            return draft, False, "not_needed"
        _check_required(rows)
        today = DealSummary.objects.filter(deal=fresh, created_at__gte=_day_start()).count()
        if today >= MAX_PER_DAY:
            seconds = int((_day_start() + dt.timedelta(days=1) - timezone.now()).total_seconds())
            raise DomainError("rate_limited", "Too many summaries today.", 429, {"retry_after": max(seconds, 1)})
        fields, ran = _ai_fill(fresh, confirmed, rows)  # outside the lock: it can take seconds
        with transaction.atomic():
            locked = Deal.objects.select_for_update(no_key=True).select_related("startup").get(pk=deal.pk)
            confirmed_now, _ = _confirmed(locked)
            if _source_hash(confirmed_now) != digest or locked.status != fresh.status:
                continue  # a term moved while the model worked: start over on the new state
            summary = _insert(locked, party, confirmed_now, fields)
        return summary, True, "ran" if ran else "skipped"
    raise DomainError("conflict", "The deal changed while the summary was being prepared. Try again.", 409)


def _insert(deal: Deal, party: str, confirmed: dict[str, Term], fields: list[dict[str, Any]]) -> DealSummary:
    values = {k: t.value for k, t in confirmed.items()}
    sources = dict.fromkeys(values, "confirmed_term")
    conflicts: list[dict[str, Any]] = []
    required_members = {
        m
        for key in required.required_keys(values.get("instrument"), values.get("funding_mode"))
        for m in required.members(key)
    }
    for field in fields:
        key, value = field["key"], field["value"]
        if key in confirmed:
            if value != confirmed[key].value:
                conflicts.append({"term_key": key, "confirmed_value": confirmed[key].value, "extracted_value": value})
        elif key not in required_members:
            values[key], sources[key] = value, "ai_extracted"
    unconfirmed = [
        {"key": t.key, "state": t.state} for t in Term.objects.filter(deal=deal).exclude(state=TermState.CONFIRMED)
    ]
    unconfirmed.sort(key=lambda row: terms.TERM_KEYS.index(row["key"]))
    investor_pct = Decimal(str(settings_service.get("platform_fee_investor_pct")))
    founder_pct = Decimal(str(settings_service.get("platform_fee_founder_pct")))
    DealSummary.objects.filter(deal=deal, status=S.Status.DRAFT).update(
        status=S.Status.SUPERSEDED, superseded_reason=S.SupersededReason.NEW_VERSION, updated_at=timezone.now()
    )
    last = DealSummary.objects.filter(deal=deal).order_by("-version").values_list("version", flat=True).first()
    summary = DealSummary.objects.create(
        deal=deal,
        version=(last or 0) + 1,
        terms={k: values[k] for k in terms.TERM_KEYS if k in values},
        term_sources=sources,
        unconfirmed_terms=unconfirmed,
        conflicts=conflicts,
        fees=compute_fees(values, investor_pct, founder_pct),
        fee_rates={"investor_fee_pct": f"{investor_pct:.2f}", "founder_fee_pct": f"{founder_pct:.2f}"},
        source_hash=_source_hash(confirmed),
        created_by_party=party,
    )
    if deal.status == DealStatus.OPEN:
        status.transition(deal, DealStatus.SUMMARY_PENDING)
    findings: list[dict[str, Any]] = []
    for step in _deterministic:
        findings.extend(step(summary))
    summary.review_findings = findings
    if _async:
        summary.review_status = S.ReviewStatus.PENDING
    summary.save(update_fields=["review_findings", "review_status", "updated_at"])
    for step_async in _async:
        transaction.on_commit(lambda fn=step_async, row=summary: fn(row))  # type: ignore[misc]
    audit.record(
        actor=None,
        action="deal.summary_created",
        target_type="deal",
        target_id=deal.pk,
        data={"deal_id": str(deal.pk), "version": summary.version},
    )
    events.emit(
        "deal.summary_ready",
        {"deal_id": str(deal.pk), "version": summary.version},
        dedupe_key=f"deal.summary_ready:{deal.pk}:{summary.version}",
    )
    _notify_both(deal, "deal.summary_ready", summary, "The deal summary is ready to review.")
    publish(deal, summary)
    return summary


def _notify_both(deal: Deal, kind: str, summary: DealSummary, body: str) -> None:
    for user_id in (deal.founder_id, deal.investor_id):
        notify(
            user_id,
            kind,
            body=body,
            payload={"deal_id": str(deal.pk), "version": summary.version, "startup_name": deal.startup.name},
            path=f"/deals/{deal.pk}",
            dedupe_key=f"{kind}:{deal.pk}:{summary.version}:{user_id}",
        )


# --- confirming ------------------------------------------------------------------------------------------


def _latest_draft_for_update(deal: Deal, version: int) -> DealSummary:
    newest = latest(deal)
    if newest is None:
        raise DomainError("not_found", "Not found.", 404)
    if newest.version != version or newest.status not in (S.Status.DRAFT, S.Status.CONFIRMED):
        raise VersionConflict(newest.version)
    return DealSummary.objects.select_for_update().get(pk=newest.pk)


def confirm(user: User, deal: Deal, version: int) -> DealSummary:
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).select_related("startup").get(pk=deal.pk)
        summary = _latest_draft_for_update(locked, version)
        if summary.status == S.Status.CONFIRMED:
            return summary
        review.expire_pending(summary)
        if summary.review_status == S.ReviewStatus.PENDING:
            raise DomainError("review_pending", "The review is still running. Try again in a moment.", 409)
        blocking = [f for f in summary.review_findings if f.get("blocking")]
        if blocking:
            raise DomainError("summary_invalid", "The summary has issues to resolve.", 422, {"findings": blocking})
        column = f"{party}_confirmed_at"
        if getattr(summary, column) is not None:
            return summary
        setattr(summary, column, timezone.now())
        both = summary.founder_confirmed_at is not None and summary.investor_confirmed_at is not None
        if both:
            summary.status = S.Status.CONFIRMED
        summary.save()
        if both:
            status.transition(locked, DealStatus.AGREED)
            for action in ("deal.summary_confirmed", "deal.agreed"):
                audit.record(
                    actor=user,
                    action=action,
                    target_type="deal",
                    target_id=locked.pk,
                    data={"deal_id": str(locked.pk), "version": summary.version},
                )
            events.emit(
                "deal.summary_confirmed",
                {"deal_id": str(locked.pk), "version": summary.version},
                dedupe_key=f"deal.summary_confirmed:{locked.pk}:{summary.version}",
            )
            events.emit(
                "deal.agreed",
                {"deal_id": str(locked.pk), "summary_version": summary.version},
                dedupe_key=f"deal.agreed:{locked.pk}:{summary.version}",
            )
            _notify_both(locked, "deal.summary_confirmed", summary, "Both parties confirmed the deal summary.")
        else:
            audit.record(
                actor=user,
                action="deal.summary_party_confirmed",
                target_type="deal",
                target_id=locked.pk,
                data={"deal_id": str(locked.pk), "version": summary.version, "party": party},
            )
        publish(locked, summary)
    return summary


# --- requesting changes and resets -----------------------------------------------------------------------


def request_changes(user: User, deal: Deal, version: int, message: str) -> DealSummary:
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        summary = _latest_draft_for_update(locked, version)
        if summary.status != S.Status.DRAFT:
            raise VersionConflict(summary.version)
        summary.status = S.Status.SUPERSEDED
        summary.superseded_reason = S.SupersededReason.CHANGES_REQUESTED
        summary.changes_message = message
        summary.changes_requested_by = party
        summary.save()
        status.transition(locked, DealStatus.OPEN)
        messages.post_system_message(
            locked,
            f"{party.capitalize()} requested changes to the deal summary: {message}",
            {"kind": "changes_requested", "party": party},
        )
        audit.record(
            actor=user,
            action="deal.summary_changes_requested",
            target_type="deal",
            target_id=locked.pk,
            data={"deal_id": str(locked.pk), "version": summary.version, "party": party},
        )
        publish(locked, summary)
    return summary


def on_term_change(deal: Deal, term: Term, kind: str, previous: dict[str, Any] | None) -> None:
    """A changed, added or removed term withdraws the draft summary (module rule 11)."""
    if kind not in ("created", "value_changed", "removed"):
        return
    draft = DealSummary.objects.select_for_update().filter(deal=deal, status=S.Status.DRAFT).first()
    if draft is None:
        return
    draft.status = S.Status.SUPERSEDED
    draft.superseded_reason = S.SupersededReason.TERMS_CHANGED
    draft.save()
    if deal.status == DealStatus.SUMMARY_PENDING:
        status.transition(deal, DealStatus.OPEN)
    messages.post_system_message(
        deal,
        "The deal summary was withdrawn because a term changed. Finalise again when you are ready.",
        {"kind": "summary_withdrawn"},
    )
    publish(deal, draft)


def on_reopen(deal: Deal, *, actor: Any, reason: str) -> None:
    """A reopened deal supersedes its confirmed summary (used by the LEGAL request-changes flow)."""
    confirmed = DealSummary.objects.select_for_update().filter(deal=deal, status=S.Status.CONFIRMED).first()
    if confirmed is None:
        return
    confirmed.status = S.Status.SUPERSEDED
    confirmed.superseded_reason = S.SupersededReason.REOPENED
    confirmed.save()
    publish(deal, confirmed)


def register() -> None:
    from crowdraise.deals import registry

    terms.register_change_hook(on_term_change)
    if on_reopen not in registry.on_reopen:
        registry.on_reopen.append(on_reopen)


__all__ = ["Party", "confirm", "create", "latest", "register_review_hooks", "request_changes", "shape", "summary_for"]
