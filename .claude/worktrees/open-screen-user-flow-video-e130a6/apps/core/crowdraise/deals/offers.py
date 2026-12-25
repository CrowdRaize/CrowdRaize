"""Structured investment offers, automatic proportional equity calculation, and mutual deal finalization."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import structlog
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.deals import messages, services, summary, terms
from crowdraise.deals.messages import iso
from crowdraise.deals.models import (
    Deal,
    DealOffer,
    DealStatus,
    DealSummary,
    Proposer,
    SenderKind,
    Term,
    TermState,
)
from crowdraise.notifications import notify
from crowdraise.platform import money, rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

MIN_OFFER_MINOR = 100  # $1.00
EQUITY_QUANT = Decimal("0.0001")
TERM_PCT_QUANT = Decimal("0.01")


def format_pct(value: Decimal | str | None) -> str | None:
    if value is None:
        return None
    d = Decimal(str(value)).normalize()
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def calculate_equity(
    investment_amount_minor: int,
    funding_ask_minor: int | None,
    equity_offered_pct: Decimal | None,
) -> Decimal | None:
    """Equity (%) = (Investor's Offer / Founder's Funding Ask) * Originally Offered Equity (%)."""
    if not funding_ask_minor or funding_ask_minor <= 0 or equity_offered_pct is None or equity_offered_pct <= 0:
        return None
    raw = (Decimal(investment_amount_minor) / Decimal(funding_ask_minor)) * Decimal(str(equity_offered_pct))
    calculated = raw.quantize(EQUITY_QUANT, rounding=ROUND_HALF_UP)
    if calculated <= 0:
        return Decimal("0.0001")
    if calculated > Decimal("100"):
        return Decimal("100.0000")
    return calculated


def implied_pre_money_minor(investment_amount_minor: int, equity_pct: Decimal) -> int:
    """Compute pre-money valuation in minor units from investment amount and equity %."""
    if equity_pct <= 0 or equity_pct >= Decimal("100"):
        return max(investment_amount_minor, 1)
    post_money = (Decimal(investment_amount_minor) * Decimal("100")) / equity_pct
    pre_money = int((post_money - Decimal(investment_amount_minor)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return max(pre_money, 1)


def _parse_decimal(raw: Any, field: str) -> Decimal:
    if isinstance(raw, bool):
        raise DomainError("validation_error", "Invalid input.", 422, {"fields": {field: ["Must be a number."]}})
    try:
        val = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise DomainError(
            "validation_error", "Invalid input.", 422, {"fields": {field: ["Must be a number."]}}
        ) from None
    if not val.is_finite():
        raise DomainError("validation_error", "Invalid input.", 422, {"fields": {field: ["Must be a finite number."]}})
    return val


def shape_offer(offer: DealOffer) -> dict[str, Any]:
    return {
        "id": str(offer.pk),
        "deal_id": str(offer.deal_id),
        "version": offer.version,
        "proposed_by": offer.proposed_by,
        "investment_amount_minor": offer.investment_amount_minor,
        "currency": offer.currency,
        "auto_calculated_equity_pct": format_pct(offer.auto_calculated_equity_pct),
        "equity_pct": format_pct(offer.equity_pct),
        "is_custom_equity": offer.is_custom_equity,
        "note": offer.note,
        "status": offer.status,
        "responded_by": offer.responded_by,
        "responded_at": iso(offer.responded_at) if offer.responded_at else None,
        "rejection_reason": offer.rejection_reason,
        "created_at": iso(offer.created_at),
    }


def latest_offer(deal: Deal) -> DealOffer | None:
    return DealOffer.objects.filter(deal=deal).order_by("-version").first()


def list_offers(deal: Deal) -> dict[str, Any]:
    rows = list(DealOffer.objects.filter(deal=deal).order_by("-version"))
    startup = deal.startup
    return {
        "offers": [shape_offer(r) for r in rows],
        "startup_terms": {
            "funding_ask_minor": startup.funding_ask_minor,
            "equity_offered_pct": format_pct(startup.equity_offered_pct),
            "currency": startup.currency,
        },
        "deal_status": deal.status,
        "locked": deal.status not in (DealStatus.OPEN, DealStatus.SUMMARY_PENDING),
    }


def _term_equity_str(equity_pct: Decimal) -> str:
    q = equity_pct.quantize(TERM_PCT_QUANT, rounding=ROUND_HALF_UP)
    if q < Decimal("0.01"):
        q = Decimal("0.01")
    if q > Decimal("100.00"):
        q = Decimal("100.00")
    return f"{q:.2f}"


def _sync_term(
    deal: Deal,
    *,
    key: str,
    value: Any,
    proposed_by: str,
    confirm_both: bool = False,
) -> Term:
    now = timezone.now()
    term = Term.objects.select_for_update().filter(deal=deal, key=key).first()
    if term is None:
        term = Term.objects.create(
            deal=deal,
            key=key,
            value=value,
            proposed_by=proposed_by,
            state=TermState.CONFIRMED if confirm_both else TermState.PENDING,
            founder_agreed_version=1 if (confirm_both or proposed_by == Proposer.FOUNDER) else None,
            investor_agreed_version=1 if (confirm_both or proposed_by == Proposer.INVESTOR) else None,
            last_changed_at=now,
        )
    else:
        changed = term.value != value
        if changed:
            term.value = value
            term.version += 1
            term.proposed_by = proposed_by
            term.last_changed_at = now
            term.founder_agreed_version = None
            term.investor_agreed_version = None
            term.state = TermState.UNDER_DISCUSSION
        if confirm_both:
            term.founder_agreed_version = term.version
            term.investor_agreed_version = term.version
            term.state = TermState.CONFIRMED
            term.discussion_count = 0
            term.discussion_started_at = None
        else:
            if proposed_by == Proposer.FOUNDER:
                term.founder_agreed_version = term.version
            elif proposed_by == Proposer.INVESTOR:
                term.investor_agreed_version = term.version
        term.save()
    return term


def _ensure_required_terms_confirmed(deal: Deal, offer: DealOffer, actor_party: str) -> None:
    """Confirm core terms from an accepted offer and fill standard defaults for any missing required keys."""
    startup = deal.startup
    equity_str = _term_equity_str(offer.equity_pct)
    pre_money = implied_pre_money_minor(offer.investment_amount_minor, offer.equity_pct)

    core_values: dict[str, Any] = {
        "instrument": "equity",
        "currency": offer.currency or "USD",
        "investment_amount": offer.investment_amount_minor,
        "equity_pct": equity_str,
        "pre_money_valuation": pre_money,
    }
    for key, val in core_values.items():
        _sync_term(deal, key=key, value=val, proposed_by=actor_party, confirm_both=True)

    # Confirm default boilerplate terms ONLY if not already set by the parties (preserves any negotiated custom terms)
    existing_keys = set(Term.objects.filter(deal=deal).values_list("key", flat=True))
    due = (timezone.localdate() + timedelta(days=90)).isoformat()
    gov_state = (startup.entity_state or "DE").upper()
    if gov_state not in terms.US_STATE_CODES:
        gov_state = "DE"

    defaults: dict[str, Any] = {
        "funding_mode": "lump_sum",
        "cooling_off_days": 7,
        "governing_law": gov_state,
        "milestones": [
            {
                "seq": 1,
                "title": "Initial closing & product delivery",
                "description": f"Milestone aligned with agreed investment in {startup.name}.",
                "release_amount": offer.investment_amount_minor,
                "due_date": due,
            }
        ],
    }
    for key, default_val in defaults.items():
        if key not in existing_keys:
            _sync_term(deal, key=key, value=default_val, proposed_by=actor_party, confirm_both=True)
        else:
            # Keep a single milestone in sync with the agreed investment amount.
            t = Term.objects.select_for_update().get(deal=deal, key=key)
            if key == "milestones" and isinstance(t.value, list) and len(t.value) == 1:
                row0 = dict(t.value[0])
                if row0.get("release_amount") != offer.investment_amount_minor:
                    row0["release_amount"] = offer.investment_amount_minor
                    t.value = [row0]
                    t.version += 1
            t.founder_agreed_version = t.version
            t.investor_agreed_version = t.version
            t.state = TermState.CONFIRMED
            t.save()

    # If a funding_mode=phased was set without funding_phases, add a matching single phase
    fm = Term.objects.filter(deal=deal, key="funding_mode").values_list("value", flat=True).first()
    if fm == "phased" and "funding_phases" not in existing_keys:
        _sync_term(
            deal,
            key="funding_phases",
            value=[{"seq": 1, "amount": offer.investment_amount_minor, "due_date": due}],
            proposed_by=actor_party,
            confirm_both=True,
        )


def _broadcast_offer(deal: Deal, offer: DealOffer) -> None:
    from crowdraise.dashboards import cache as dash_cache

    rt.publish(f"room:{deal.pk}", "offer.updated", {"offer": shape_offer(offer)})
    rt.publish(f"room:{deal.pk}", "deal.updated", {"deal_id": str(deal.pk), "status": deal.status})
    for role, uid in (("founder", deal.founder_id), ("investor", deal.investor_id)):
        dash_cache.invalidate(role, uid)
        rt.publish(f"dashboard:{uid}", "dashboard.invalidate", {"reason": "offer_updated"})


def submit_offer(
    user: User,
    deal: Deal,
    *,
    investment_amount_minor: int,
    equity_pct: Any = None,
    note: str = "",
) -> DealOffer:
    """Submit a new investment offer (or counteroffer) with automatic proportional equity calculation."""
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    if not isinstance(investment_amount_minor, int) or isinstance(investment_amount_minor, bool):
        raise DomainError(
            "invalid_offer",
            "Investment amount must be a whole number in minor units (cents).",
            422,
            {"fields": {"investment_amount_minor": ["Must be a positive whole number."]}},
        )
    if investment_amount_minor < MIN_OFFER_MINOR or investment_amount_minor > terms.MAX_MONEY:
        raise DomainError(
            "invalid_offer",
            "Investment amount must be at least $1.00 and within supported limits.",
            422,
            {"fields": {"investment_amount_minor": ["Must be at least $1.00."]}},
        )
    clean_note = str(note or "").strip()[:1000]

    with transaction.atomic():
        row = Deal.objects.select_for_update().select_related("startup", "founder", "investor").get(pk=deal.pk)
        if row.status not in (DealStatus.OPEN, DealStatus.SUMMARY_PENDING):
            raise DomainError(
                "deal_locked", "Offers can no longer be submitted on this deal.", 409, {"status": row.status}
            )

        startup = row.startup
        auto_eq = calculate_equity(investment_amount_minor, startup.funding_ask_minor, startup.equity_offered_pct)

        if equity_pct is None or str(equity_pct).strip() == "":
            if auto_eq is None:
                raise DomainError(
                    "validation_error",
                    "Specify an equity percentage because the startup has no funding ask or offered equity set.",
                    422,
                    {"fields": {"equity_pct": ["Required when startup valuation is not configured."]}},
                )
            final_eq = auto_eq
            is_custom = False
        else:
            final_eq = _parse_decimal(equity_pct, "equity_pct").quantize(EQUITY_QUANT, rounding=ROUND_HALF_UP)
            if final_eq <= 0 or final_eq > Decimal("100"):
                raise DomainError(
                    "invalid_offer",
                    "Equity percentage must be greater than 0% and at most 100%.",
                    422,
                    {"fields": {"equity_pct": ["Must be between 0.0001% and 100%."]}},
                )
            is_custom = auto_eq is None or abs(final_eq - auto_eq) >= Decimal("0.0001")

        # Duplicate offer check: same party submitting identical pending offer
        active_pending = DealOffer.objects.select_for_update().filter(deal=row, status=DealOffer.Status.PENDING).first()
        if (
            active_pending is not None
            and active_pending.proposed_by == party
            and active_pending.investment_amount_minor == investment_amount_minor
            and active_pending.equity_pct == final_eq
            and active_pending.note == clean_note
        ):
            raise DomainError("duplicate_offer", "An identical pending offer has already been submitted.", 409)

        # Mark any previous pending offer as countered (if other party) or superseded (if same party)
        now = timezone.now()
        if active_pending is not None:
            active_pending.status = (
                DealOffer.Status.COUNTERED if active_pending.proposed_by != party else DealOffer.Status.SUPERSEDED
            )
            active_pending.responded_by = party
            active_pending.responded_at = now
            active_pending.save(update_fields=["status", "responded_by", "responded_at", "updated_at"])

        next_version = 1 + (DealOffer.objects.filter(deal=row).aggregate(v=Max("version"))["v"] or 0)
        offer = DealOffer.objects.create(
            deal=row,
            version=next_version,
            proposed_by=party,
            investment_amount_minor=investment_amount_minor,
            currency=startup.currency or "USD",
            auto_calculated_equity_pct=auto_eq,
            equity_pct=final_eq,
            is_custom_equity=is_custom,
            note=clean_note,
            status=DealOffer.Status.PENDING,
        )

        # Keep shared Term Sheet synced with the offer
        _sync_term(row, key="instrument", value="equity", proposed_by=party)
        _sync_term(row, key="currency", value=offer.currency, proposed_by=party)
        _sync_term(row, key="investment_amount", value=offer.investment_amount_minor, proposed_by=party)
        _sync_term(row, key="equity_pct", value=_term_equity_str(offer.equity_pct), proposed_by=party)
        _sync_term(
            row,
            key="pre_money_valuation",
            value=implied_pre_money_minor(offer.investment_amount_minor, offer.equity_pct),
            proposed_by=party,
        )

        # If a draft DealSummary existed, supersede it because offer terms changed
        DealSummary.objects.filter(deal=row, status=DealSummary.Status.DRAFT).update(
            status=DealSummary.Status.SUPERSEDED,
            superseded_reason=DealSummary.SupersededReason.TERMS_CHANGED,
            updated_at=now,
        )
        if row.status == DealStatus.SUMMARY_PENDING:
            from crowdraise.deals import status as deal_status

            deal_status.transition(row, DealStatus.OPEN)

        verb = "countered with" if (active_pending is not None and active_pending.proposed_by != party) else "submitted"
        amt_str = money.format(offer.investment_amount_minor, offer.currency)
        eq_str = format_pct(offer.equity_pct)
        custom_suffix = " (custom equity)" if offer.is_custom_equity else " (auto-calculated equity)"
        note_suffix = f" — Note: {clean_note}" if clean_note else ""
        messages.post_system_message(
            row,
            f"{party.capitalize()} {verb} an investment offer: {amt_str} "
            f"for {eq_str}% equity{custom_suffix}.{note_suffix}",
            {"offer_id": str(offer.pk), "offer_version": offer.version, "action": "offer_submitted"},
            kind=SenderKind.SYSTEM,
        )

        audit.record(
            actor=user,
            action="deal.offer_submitted",
            target_type="deal",
            target_id=row.pk,
            data={
                "offer_id": str(offer.pk),
                "version": offer.version,
                "party": party,
                "investment_amount_minor": offer.investment_amount_minor,
                "equity_pct": str(offer.equity_pct),
                "is_custom_equity": offer.is_custom_equity,
            },
        )
        events.emit(
            "deal.offer_updated",
            {
                "deal_id": str(row.pk),
                "offer_id": str(offer.pk),
                "status": offer.status,
                "founder_id": str(row.founder_id),
                "investor_id": str(row.investor_id),
            },
            dedupe_key=f"deal.offer:{offer.pk}:submitted",
        )
        counterpart_id = row.investor_id if party == "founder" else row.founder_id
        notify(
            counterpart_id,
            "deal.message",
            body=f"{party.capitalize()} {verb} an offer of {amt_str} for {eq_str}% equity on {startup.name}.",
            payload={"deal_id": str(row.pk), "offer_id": str(offer.pk), "startup_name": startup.name},
            path=f"/deals/{row.pk}",
            dedupe_key=f"deal.offer_submitted:{offer.pk}",
        )
        _broadcast_offer(row, offer)
    return offer


def respond_offer(
    user: User,
    deal: Deal,
    offer_id: UUID,
    *,
    action: str,
    rejection_reason: str = "",
    investment_amount_minor: int | None = None,
    equity_pct: Any = None,
    note: str = "",
) -> DealOffer:
    """Accept, reject, or counter a pending offer."""
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    if action not in ("accept", "reject", "counter"):
        raise DomainError("validation_error", "Action must be accept, reject, or counter.", 422)

    with transaction.atomic():
        row = Deal.objects.select_for_update().select_related("startup", "founder", "investor").get(pk=deal.pk)
        if row.status not in (DealStatus.OPEN, DealStatus.SUMMARY_PENDING):
            raise DomainError(
                "deal_locked", "Offers can no longer be changed on this deal.", 409, {"status": row.status}
            )
        offer = DealOffer.objects.select_for_update().filter(pk=offer_id, deal=row).first()
        if offer is None:
            raise DomainError("not_found", "Offer not found.", 404)
        if offer.status != DealOffer.Status.PENDING:
            raise DomainError("offer_not_pending", "This offer is no longer pending.", 409, {"status": offer.status})
        if offer.proposed_by == party:
            raise DomainError("cannot_respond_own_offer", "You cannot respond to your own offer.", 409)

        if action == "counter":
            counter_amount = (
                investment_amount_minor if investment_amount_minor is not None else offer.investment_amount_minor
            )
            # Delegate to submit_offer (inside same transaction via savepoint-safe logic)
            return submit_offer(
                user,
                row,
                investment_amount_minor=counter_amount,
                equity_pct=equity_pct,
                note=note,
            )

        now = timezone.now()
        amt_str = money.format(offer.investment_amount_minor, offer.currency)
        eq_str = format_pct(offer.equity_pct)
        counterpart_id = row.investor_id if party == "founder" else row.founder_id

        if action == "accept":
            offer.status = DealOffer.Status.ACCEPTED
            offer.responded_by = party
            offer.responded_at = now
            offer.save(update_fields=["status", "responded_by", "responded_at", "updated_at"])
            _ensure_required_terms_confirmed(row, offer, party)
            messages.post_system_message(
                row,
                f"{party.capitalize()} accepted the investment offer: {amt_str} for {eq_str}% equity. "
                "Both parties can now confirm and finalize the deal.",
                {"offer_id": str(offer.pk), "offer_version": offer.version, "action": "offer_accepted"},
                kind=SenderKind.SYSTEM,
            )
            audit.record(
                actor=user,
                action="deal.offer_accepted",
                target_type="deal",
                target_id=row.pk,
                data={"offer_id": str(offer.pk), "version": offer.version, "party": party},
            )
            notify(
                counterpart_id,
                "deal.summary_ready",
                body=f"{party.capitalize()} accepted your offer of {amt_str} for {eq_str}% equity "
                f"on {row.startup.name}.",
                payload={"deal_id": str(row.pk), "offer_id": str(offer.pk), "startup_name": row.startup.name},
                path=f"/deals/{row.pk}",
                dedupe_key=f"deal.offer_accepted:{offer.pk}",
            )
        else:
            clean_reason = str(rejection_reason or "").strip()[:500]
            offer.status = DealOffer.Status.REJECTED
            offer.responded_by = party
            offer.responded_at = now
            offer.rejection_reason = clean_reason
            offer.save(update_fields=["status", "responded_by", "responded_at", "rejection_reason", "updated_at"])
            reason_suffix = f" Reason: {clean_reason}" if clean_reason else ""
            messages.post_system_message(
                row,
                f"{party.capitalize()} rejected the investment offer ({amt_str} for {eq_str}% equity).{reason_suffix}",
                {"offer_id": str(offer.pk), "offer_version": offer.version, "action": "offer_rejected"},
                kind=SenderKind.SYSTEM,
            )
            audit.record(
                actor=user,
                action="deal.offer_rejected",
                target_type="deal",
                target_id=row.pk,
                data={"offer_id": str(offer.pk), "version": offer.version, "party": party},
            )
            notify(
                counterpart_id,
                "deal.message",
                body=f"{party.capitalize()} rejected your offer on {row.startup.name}.",
                payload={"deal_id": str(row.pk), "offer_id": str(offer.pk), "startup_name": row.startup.name},
                path=f"/deals/{row.pk}",
                dedupe_key=f"deal.offer_rejected:{offer.pk}",
            )

        events.emit(
            "deal.offer_updated",
            {
                "deal_id": str(row.pk),
                "offer_id": str(offer.pk),
                "status": offer.status,
                "founder_id": str(row.founder_id),
                "investor_id": str(row.investor_id),
            },
            dedupe_key=f"deal.offer:{offer.pk}:{offer.status}",
        )
        _broadcast_offer(row, offer)
        return offer


def finalize_deal(user: User, deal: Deal) -> dict[str, Any]:
    """Mutually confirm agreed deal terms; once both confirm, transition to Contracts and auto-generate Draft v1."""
    party = services.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)

    with transaction.atomic():
        row = Deal.objects.select_for_update().select_related("startup", "founder", "investor").get(pk=deal.pk)
        if row.status in (DealStatus.CONTRACTING, DealStatus.CONTRACTED) and row.contract_id is not None:
            latest_sum = summary.latest(row)
            return {
                "deal_id": str(row.pk),
                "deal_status": row.status,
                "contract_id": str(row.contract_id),
                "summary": summary.shape(latest_sum, party) if latest_sum else None,
                "mutually_confirmed": True,
                "founder_confirmed": True,
                "investor_confirmed": True,
            }
        if row.status == DealStatus.ABANDONED:
            raise DomainError("deal_locked", "An abandoned deal cannot be finalized.", 409)

        # If an accepted offer exists, ensure all required terms are confirmed from it
        accepted = DealOffer.objects.filter(deal=row, status=DealOffer.Status.ACCEPTED).order_by("-version").first()
        if accepted is not None:
            _ensure_required_terms_confirmed(row, accepted, party)

    # Create or reuse draft summary outside the lock (summary.create manages its own lock)
    current = summary.latest(deal)
    if current is None or current.status != DealSummary.Status.DRAFT:
        current, _, _ = summary.create(user, deal)

    # Do not let a slow async advisory LLM review block mutual finalization
    with transaction.atomic():
        locked_sum = DealSummary.objects.select_for_update().get(pk=current.pk)
        if locked_sum.review_status == DealSummary.ReviewStatus.PENDING:
            locked_sum.review_status = DealSummary.ReviewStatus.NOT_RUN
            locked_sum.save(update_fields=["review_status", "updated_at"])

    confirmed = summary.confirm(user, deal, current.version)
    refreshed = Deal.objects.select_related("startup", "founder", "investor").get(pk=deal.pk)

    contract_id: str | None = str(refreshed.contract_id) if refreshed.contract_id else None
    if confirmed.status == DealSummary.Status.CONFIRMED:
        from crowdraise.contracts import services as contract_services
        from crowdraise.legal import drafts as legal_drafts

        if contract_id is None:
            try:
                contract = contract_services.create_from_deal(refreshed, actor=user, reason="mutual_deal_finalization")
                contract_id = str(contract.pk)
            except DomainError as exc:
                if exc.code == "contract_exists" and exc.details.get("contract_id"):
                    contract_id = str(exc.details["contract_id"])
                else:
                    raise
        # Auto-generate Draft v1 from agreed terms + chat transcript so it's immediately ready
        if contract_id is not None:
            try:
                legal_drafts.create_draft(user, UUID(contract_id))
            except Exception as exc:
                logger.warning("deals.finalize_draft_failed", contract_id=contract_id, error=type(exc).__name__)
        refreshed.refresh_from_db()
        from crowdraise.dashboards import cache as dash_cache

        for role, uid in (("founder", refreshed.founder_id), ("investor", refreshed.investor_id)):
            dash_cache.invalidate(role, uid)
            rt.publish(f"dashboard:{uid}", "dashboard.invalidate", {"reason": "deal_finalized"})
        rt.publish(
            f"room:{refreshed.pk}",
            "deal.updated",
            {"deal_id": str(refreshed.pk), "status": refreshed.status, "contract_id": contract_id},
        )
    else:
        messages.post_system_message(
            refreshed,
            f"{party.capitalize()} confirmed the final deal terms. "
            "Waiting for the other party to confirm and finalize.",
            {"summary_version": confirmed.version, "action": "party_confirmed"},
            kind=SenderKind.SYSTEM,
        )
        from crowdraise.dashboards import cache as dash_cache

        for role, uid in (("founder", refreshed.founder_id), ("investor", refreshed.investor_id)):
            dash_cache.invalidate(role, uid)
            rt.publish(f"dashboard:{uid}", "dashboard.invalidate", {"reason": "deal_party_confirmed"})

    return {
        "deal_id": str(refreshed.pk),
        "deal_status": refreshed.status,
        "contract_id": contract_id,
        "summary": summary.shape(confirmed, party),
        "mutually_confirmed": confirmed.status == DealSummary.Status.CONFIRMED,
        "founder_confirmed": confirmed.founder_confirmed_at is not None,
        "investor_confirmed": confirmed.investor_confirmed_at is not None,
    }
