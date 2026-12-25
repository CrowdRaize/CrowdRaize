"""Recent-activity feed built from fixed text templates (DASH-A16). Plain text, short names, no emails."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from crowdraise.contracts.models import Contract
from crowdraise.dashboards import readers
from crowdraise.dashboards.constants import ACTIVITY_LIMIT, STATE_LABELS
from crowdraise.deals.models import Deal


def usd(minor: int) -> str:
    return f"${minor / 100:,.2f}"


def iso(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def founder_activity(
    user_deals: Sequence[Deal],
    contracts: Sequence[Contract],
    phases: Sequence[Mapping[str, Any]],
    milestones: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    ids = [c.pk for c in contracts]
    by_id: dict[UUID, Contract] = {c.pk: c for c in contracts}
    ms = {m["id"]: m for m in milestones}
    items: list[dict[str, Any]] = []
    for t in readers.transitions_since(ids, ACTIVITY_LIMIT):
        c = by_id[t["contract_id"]]
        items.append(
            {
                "kind": "contract.state",
                "text": f"Your contract with {readers.short_name(c.investor)} for {c.startup.name} is now "
                f"{STATE_LABELS.get(t['to_status'], t['to_status'].lower())}.",
                "at": t["created_at"],
                "link": f"/contracts/{c.pk}",
            }
        )
    paid = sorted(
        (p for p in phases if p["status"] == "paid" and p["paid_at"]), key=lambda p: p["paid_at"], reverse=True
    )
    for p in paid[:ACTIVITY_LIMIT]:
        c = by_id[p["contract_id"]]
        items.append(
            {
                "kind": "funding.paid",
                "text": f"{readers.short_name(c.investor)} paid {usd(p['amount_minor'])} for {c.startup.name} "
                f"(payment {p['seq']}).",
                "at": p["paid_at"],
                "link": f"/contracts/{c.pk}",
            }
        )
    for r in readers.releases_for(ids, ACTIVITY_LIMIT):
        c = by_id[r["milestone__contract_id"]]
        items.append(
            {
                "kind": "release.completed",
                "text": f"Milestone {r['milestone__seq']} of {c.startup.name} was released: {usd(r['gross_minor'])} "
                f"(platform fee {usd(r['fee_minor'])}).",
                "at": r["created_at"],
                "link": f"/contracts/{c.pk}?milestone={r['milestone_id']}#milestones",
            }
        )
    decided = [m for m in ms.values() if m["decided_at"] and m["status"] in ("approved", "rejected")]
    for m in sorted(decided, key=lambda m: m["decided_at"], reverse=True)[:ACTIVITY_LIMIT]:
        c = by_id[m["contract_id"]]
        items.append(
            {
                "kind": "milestone.decided",
                "text": f"Milestone {m['seq']} of {c.startup.name} was {m['status']}.",
                "at": m["decided_at"],
                "link": f"/contracts/{c.pk}?milestone={m['id']}#milestones",
            }
        )
    for a in readers.allocations_sent(contract_ids=ids, limit=ACTIVITY_LIMIT):
        c = by_id[a["contract_id"]]
        items.append(
            {
                "kind": "distribution.sent",
                "text": f"A distribution of {usd(a['amount_minor'])} was sent to {readers.short_name(c.investor)} "
                f"for {c.startup.name}.",
                "at": a["created_at"],
                "link": f"/distributions/{a['distribution_id']}",
            }
        )
    for d in sorted(user_deals, key=lambda d: d.created_at, reverse=True)[:ACTIVITY_LIMIT]:
        items.append(
            {
                "kind": "deal.created",
                "text": f"{readers.short_name(d.investor)} started a deal for {d.startup.name}.",
                "at": d.created_at,
                "link": f"/deals/{d.pk}",
            }
        )
    items.sort(key=lambda i: i["at"], reverse=True)
    return [{**i, "at": iso(i["at"])} for i in items[:ACTIVITY_LIMIT]]
