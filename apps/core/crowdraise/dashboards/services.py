"""Founder dashboard aggregation (DASH-F01). Nothing is stored; every number is derived at request time."""

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.dashboards import activity, deadlines, hooks, money, readers
from crowdraise.dashboards.constants import (
    CONTRACTS_LIMIT,
    FUNDING_SERIES_DAYS,
    INVESTMENTS_LIMIT,
    OFFERS_PER_STARTUP,
    PITCH_VIEWS_WINDOW_DAYS,
    RECENT_END_DAYS,
    TIMELINE_LIMIT,
)
from crowdraise.deals.models import DealStatus
from crowdraise.startups.models import Startup

logger = logging.getLogger(__name__)
OPEN_DEAL = (DealStatus.OPEN, DealStatus.SUMMARY_PENDING)
DONE_MILESTONE = ("released", "refunded")


def pct(numerator: int, denominator: int | None) -> str | None:
    if not denominator:
        return None
    value = (Decimal(numerator) * 100 / Decimal(denominator)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{value:.2f}"


def snapshot_amount(contract: Contract) -> int:
    amount = contract.terms_snapshot.get("investment_amount")
    if not isinstance(amount, int):
        logger.warning("dashboards.snapshot_amount_missing", extra={"contract_id": str(contract.pk)})
        return 0
    return amount


def _round_block(startup: Startup, raw: dict[str, Any] | None, today: date) -> dict[str, Any] | None:
    if raw is None:
        return None
    opens, closes = raw.get("opens_on"), raw.get("closes_on")
    return {
        "round_type": raw.get("round_type"),
        "opens_on": opens.isoformat() if opens else None,
        "closes_on": closes.isoformat() if closes else None,
        "days_remaining": max(0, (closes - today).days) if closes else None,
        "is_active": startup.status == "published"
        and (opens is None or opens <= today)
        and (closes is None or today <= closes),
    }


def _views_block(raw: dict[str, int] | None) -> dict[str, int] | None:
    if raw is None:
        return None
    return {"views": raw["views"], "unique_viewers": raw["unique_viewers"], "window_days": PITCH_VIEWS_WINDOW_DAYS}


def _by_contract(rows: list[dict[str, Any]]) -> dict[UUID, list[dict[str, Any]]]:
    grouped: dict[UUID, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["contract_id"]].append(row)
    return grouped


def build_founder_dashboard(user: User) -> dict[str, Any]:
    now = timezone.now()
    today = now.date()
    contracts = readers.contracts_of(user, "founder")
    startups = readers.founder_startups(user)
    deals = readers.deals_of(user, "founder")
    ids = [c.pk for c in contracts]
    mon = money.contract_money(ids)
    phases = readers.phases_for(ids)
    milestones = readers.milestones_for(ids)
    ms_by, ph_by = _by_contract(milestones), _by_contract(phases)

    committed = [c for c in contracts if c.status in cc.COMMITTED]
    committed_ids = {c.pk for c in committed}
    startup_ids = [s.pk for s in startups]
    views = hooks.pitch_views_for(startup_ids, today - timedelta(days=PITCH_VIEWS_WINDOW_DAYS)) if startups else None
    rounds = hooks.round_for(startup_ids) if startups else None

    def total(selector: Any, contracts_: list[Contract]) -> dict[str, int]:
        return money.by_currency((mon[c.pk].currency, selector(mon[c.pk])) for c in contracts_)

    deal_counts = {
        s: sum(1 for d in deals if d.status == s) for s in ("open", "summary_pending", "agreed", "contracting")
    }
    metrics: dict[str, Any] = {
        "total_raised": total(lambda m: m.raised_minor, contracts),
        "held_balance": total(lambda m: m.held_minor, contracts),
        "released": total(lambda m: m.released_gross_minor, contracts),
        "fees_deducted": total(lambda m: m.founder_fees_minor, contracts),
        "refunded": total(lambda m: m.refunded_minor, contracts),
        "committed": money.by_currency((c.currency, snapshot_amount(c)) for c in committed),
        "active_contracts": len(committed),
        "active_investors": len({c.investor_id for c in committed}),
        "pending_offers": deal_counts["open"] + deal_counts["summary_pending"],
        "deals": deal_counts,
        "pitch_views": _views_block(
            {
                "views": sum(v["views"] for v in views.values()),
                "unique_viewers": sum(v["unique_viewers"] for v in views.values()),
            }
            if views is not None
            else None
        ),
    }

    from crowdraise.deals.models import DealOffer
    from crowdraise.deals.offers import format_pct

    offer_by_deal: dict[Any, DealOffer] = {}
    if deals:
        for row in DealOffer.objects.filter(deal_id__in=[d.pk for d in deals]).order_by("deal_id", "-version"):
            if row.deal_id not in offer_by_deal:
                offer_by_deal[row.deal_id] = row

    startup_cards = []
    for s in startups:
        own = [c for c in contracts if c.startup_id == s.pk]
        own_committed = [c for c in own if c.pk in committed_ids]
        raised = sum(mon[c.pk].raised_minor for c in own)
        offers = [d for d in deals if d.startup_id == s.pk and d.status in OPEN_DEAL]
        offer_items = []
        for d in offers[:OFFERS_PER_STARTUP]:
            latest = offer_by_deal.get(d.pk)
            offer_items.append(
                {
                    "deal_id": str(d.pk),
                    "investor": {"id": str(d.investor_id), "short_name": readers.short_name(d.investor)},
                    "status": d.status,
                    "updated_at": activity.iso(d.updated_at),
                    "latest_offer": {
                        "id": str(latest.pk),
                        "investment_amount_minor": latest.investment_amount_minor,
                        "equity_pct": format_pct(latest.equity_pct),
                        "status": latest.status,
                        "proposed_by": latest.proposed_by,
                    }
                    if latest is not None
                    else None,
                }
            )
        startup_cards.append(
            {
                "id": str(s.pk),
                "name": s.name,
                "slug": s.slug,
                "tagline": s.tagline,
                "industry": s.industry,
                "stage": s.stage,
                "status": s.status,
                "currency": s.currency,
                "equity_offered_pct": f"{s.equity_offered_pct:.2f}" if s.equity_offered_pct is not None else None,
                "funding_ask_minor": s.funding_ask_minor,
                "raised_minor": raised,
                "held_minor": sum(mon[c.pk].held_minor for c in own),
                "released_minor": sum(mon[c.pk].released_gross_minor for c in own),
                "funding_progress_pct": pct(raised, s.funding_ask_minor),
                "committed_minor": sum(snapshot_amount(c) for c in own_committed),
                "committed_investors": len({c.investor_id for c in own_committed}),
                "round": _round_block(s, (rounds or {}).get(s.pk), today),
                "pitch_views": _views_block((views or {}).get(s.pk) if views is not None else None),
                "live_demo_url": s.live_demo_url,
                "offers": offer_items,
                "offers_total": len(offers),
            }
        )

    cutoff = now - timedelta(days=RECENT_END_DAYS)
    shown = [c for c in contracts if c.status not in cc.TERMINAL or c.updated_at >= cutoff][:CONTRACTS_LIMIT]
    contract_cards = []
    for c in shown:
        m = mon[c.pk]
        cur = deadlines.current_milestone(ms_by.get(c.pk, []))
        contract_cards.append(
            {
                "id": str(c.pk),
                "startup": {"id": str(c.startup_id), "name": c.startup.name},
                "investor": {"id": str(c.investor_id), "full_name": c.investor.full_name},
                "status": c.status,
                "on_hold": c.on_hold,
                "amount_minor": snapshot_amount(c),
                "currency": c.currency,
                "funded_minor": m.funded_minor,
                "held_minor": m.held_minor,
                "released_minor": m.released_gross_minor,
                "current_milestone": _milestone_ref(cur, now),
                "next_deadline": _deadline(
                    deadlines.next_deadline(c.status, ph_by.get(c.pk, []), ms_by.get(c.pk, []), now)
                ),
            }
        )

    timeline = sorted(
        (m for m in milestones if m["contract_id"] in committed_ids),
        key=lambda m: (m["due_at"] is None, m["due_at"], str(m["contract_id"]), m["seq"]),
    )[:TIMELINE_LIMIT]
    by_id = {c.pk: c for c in contracts}
    milestones_timeline = [
        {
            "id": str(m["id"]),
            "contract_id": str(m["contract_id"]),
            "startup_id": str(by_id[m["contract_id"]].startup_id),
            "seq": m["seq"],
            "title": m["title"],
            "due_at": activity.iso(m["due_at"]),
            "status": m["status"],
            "release_amount_minor": m["release_amount_minor"],
            "currency": by_id[m["contract_id"]].currency,
            "overdue": bool(m["due_at"] and m["due_at"] < now and m["status"] not in DONE_MILESTONE),
        }
        for m in timeline
    ]
    series = money.daily_funding(ids, now - timedelta(days=FUNDING_SERIES_DAYS))
    return {
        "as_of": activity.iso(now),
        "metrics": metrics,
        "startups": startup_cards,
        "contracts": contract_cards,
        "milestones_timeline": milestones_timeline,
        "funding_series": [{"date": d, "currency": cur, "amount_minor": amt} for d, cur, amt in series],
        "activity": activity.founder_activity(deals, contracts, phases, milestones),
    }


def _milestone_ref(m: dict[str, Any] | None, now: datetime) -> dict[str, Any] | None:
    if m is None:
        return None
    return {
        "id": str(m["id"]),
        "seq": m["seq"],
        "title": m["title"],
        "status": m["status"],
        "due_at": activity.iso(m["due_at"]),
        "overdue": bool(m["due_at"] and m["due_at"] < now),
    }


def _deadline(d: dict[str, Any] | None) -> dict[str, Any] | None:
    if d is None:
        return None
    return {**d, "ref_id": str(d["ref_id"]), "due_at": activity.iso(d["due_at"])}


HEALTH_ORDER = ("off_track", "at_risk", "on_track")


def build_investor_dashboard(user: User) -> dict[str, Any]:
    now = timezone.now()
    contracts = readers.contracts_of(user, "investor")
    deals = readers.deals_of(user, "investor")
    ids = [c.pk for c in contracts]
    mon = money.contract_money(ids)
    milestones, phases = readers.milestones_for(ids), readers.phases_for(ids)
    ms_by, ph_by = _by_contract(milestones), _by_contract(phases)
    allocations = readers.allocations_sent(investor=user, limit=10_000)
    alloc_by = _by_contract(allocations)

    committed = [c for c in contracts if c.status in cc.COMMITTED]
    investments_src = [c for c in contracts if c.status in (*cc.COMMITTED, cc.COMPLETED)][:INVESTMENTS_LIMIT]
    health = hooks.indicator_for(list({c.startup_id for c in investments_src}))

    def total(selector: Any) -> dict[str, int]:
        return money.by_currency((mon[c.pk].currency, selector(mon[c.pk])) for c in contracts)

    returns = money.by_currency((a["distribution__currency"], a["amount_minor"]) for a in allocations)
    deployed = total(lambda m: m.funded_minor)
    refunded = total(lambda m: m.refunded_minor)
    roi: dict[str, str] = {}
    for cur, dep in deployed.items():
        base = dep - refunded.get(cur, 0)
        roi[cur] = pct(returns.get(cur, 0), base) or "0.00" if base > 0 else "0.00"
    deal_counts = {
        s: sum(1 for d in deals if d.status == s) for s in ("open", "summary_pending", "agreed", "contracting")
    }

    investments = []
    for c in investments_src:
        m = mon[c.pk]
        own = alloc_by.get(c.pk, [])
        last = max(own, key=lambda a: a["distribution__completed_at"] or a["updated_at"]) if own else None
        current = deadlines.current_milestone(ms_by.get(c.pk, []))
        investments.append(
            {
                "contract_id": str(c.pk),
                "startup": {
                    "id": str(c.startup_id),
                    "name": c.startup.name,
                    "slug": c.startup.slug,
                    "industry": c.startup.industry,
                    "stage": c.startup.stage,
                },
                "status": c.status,
                "on_hold": c.on_hold,
                "currency": c.currency,
                "amount_minor": snapshot_amount(c),
                "deployed_minor": m.funded_minor,
                "held_minor": m.held_minor,
                "released_minor": m.released_gross_minor,
                "fees_paid_minor": m.investor_fees_minor,
                "refunded_minor": m.refunded_minor,
                "returns_minor": sum(a["amount_minor"] for a in own),
                "next_milestone": _milestone_ref(current, now),
                "next_deadline": _deadline(
                    deadlines.next_deadline(c.status, ph_by.get(c.pk, []), ms_by.get(c.pk, []), now)
                ),
                "last_distribution": {
                    "distribution_id": str(last["distribution_id"]),
                    "amount_minor": last["amount_minor"],
                    "at": activity.iso(last["distribution__completed_at"] or last["updated_at"]),
                }
                if last
                else None,
                "indicator": health[c.startup_id],
            }
        )
    counts = {k: 0 for k in ("on_track", "at_risk", "off_track", "unknown")}
    for value in health.values():
        counts[value] += 1
    worst = next((k for k in HEALTH_ORDER if counts[k]), "unknown")

    from crowdraise.deals.models import DealOffer
    from crowdraise.deals.offers import format_pct

    inv_offer_by_deal: dict[Any, DealOffer] = {}
    if deals:
        for row in DealOffer.objects.filter(deal_id__in=[d.pk for d in deals]).order_by("deal_id", "-version"):
            if row.deal_id not in inv_offer_by_deal:
                inv_offer_by_deal[row.deal_id] = row

    pending_contracts = [
        {
            "contract_id": str(c.pk),
            "deal_id": str(c.deal_id),
            "startup": {"id": str(c.startup_id), "name": c.startup.name},
            "status": c.status,
            "currency": c.currency,
            "amount_minor": snapshot_amount(c),
            "equity_pct": str(c.terms_snapshot.get("equity_pct") or ""),
            "updated_at": activity.iso(c.updated_at),
        }
        for c in contracts
        if c.status in (cc.DRAFT, cc.PENDING_SIGNATURES)
    ][:CONTRACTS_LIMIT]

    active_deals_list = []
    for d in [x for x in deals if x.status in OPEN_DEAL][:CONTRACTS_LIMIT]:
        latest = inv_offer_by_deal.get(d.pk)
        active_deals_list.append(
            {
                "deal_id": str(d.pk),
                "startup": {"id": str(d.startup_id), "name": d.startup.name},
                "status": d.status,
                "contract_id": str(d.contract_id) if d.contract_id else None,
                "updated_at": activity.iso(d.updated_at),
                "latest_offer": {
                    "id": str(latest.pk),
                    "investment_amount_minor": latest.investment_amount_minor,
                    "equity_pct": format_pct(latest.equity_pct),
                    "status": latest.status,
                    "proposed_by": latest.proposed_by,
                }
                if latest is not None
                else None,
            }
        )

    return {
        "as_of": activity.iso(now),
        "metrics": {
            "deployed": deployed,
            "released": total(lambda m: m.released_gross_minor),
            "held_balance": total(lambda m: m.held_minor),
            "fees_paid": total(lambda m: m.investor_fees_minor),
            "refunded": refunded,
            "total_returns": returns,
            "roi_pct": roi,
            "committed": money.by_currency((c.currency, snapshot_amount(c)) for c in committed),
            "startups_count": len({c.startup_id for c in investments_src}),
            "active_contracts": len(committed),
            "deals": deal_counts,
            "active_deals": sum(deal_counts.values()),
            "awaiting_my_review": readers.awaiting_review_count(user),
        },
        "portfolio_health": {"worst": worst, "counts": counts},
        "investments": investments,
        "pending_contracts": pending_contracts,
        "active_deals": active_deals_list,
    }
