# mypy: ignore-errors
# ruff: noqa
"""Shared helpers for the NEGO tests (docs/09-nego/tests/README.md section 1)."""

import json
from typing import Any

from django.utils import timezone

from crowdraise.deals import services, term_service
from crowdraise.deals.models import Term
from crowdraise.startups.models import Startup
from crowdraise.startups.tests.helpers import api, founder, investor  # noqa: F401

API = "/api/v1/deals/"
INVESTOR_LIMIT, FOUNDER_LIMIT = 7654321, 8765432
PHASES = [{"seq": n, "amount": 10_000_000, "due_date": f"2027-0{n}-01"} for n in (1, 2, 3)]
MILESTONES = [
    {"seq": 1, "title": "Alpha", "release_amount": 15_000_000, "due_date": "2027-04-01"},
    {"seq": 2, "title": "Beta", "release_amount": 15_000_000, "due_date": "2027-05-01"},
]
REQUIRED = {
    "instrument": "equity", "investment_amount": 30_000_000, "currency": "USD", "funding_mode": "phased",
    "funding_phases": PHASES, "milestones": MILESTONES, "cooling_off_days": 14, "governing_law": "DE",
    "pre_money_valuation": 270_000_000, "equity_pct": 10,
}  # fmt: skip


def make_deal(stage: str = "mvp", industry: str = "fintech") -> tuple[Any, Any, Any]:
    f, i = founder(), investor()
    s = Startup.objects.create(
        owner=f, name="Acme", slug=f"acme-{f.pk.hex[:8]}", industry=industry, stage=stage,
        status="published", published_at=timezone.now(),
    )  # fmt: skip
    deal, _ = services.create_or_get(i, s.pk)
    return f, i, deal


def put(deal: Any, user: Any, key: str, value: Any, party: str = "founder") -> Term:
    return term_service.propose_or_change(deal, key=key, value=value, base_version=None, proposed_by=party, actor=user)[
        0
    ]


def confirm(deal: Any, f: Any, i: Any, term: Term) -> None:
    term_service.agree(deal, party="founder", actor=f, key=term.key, version=term.version)
    term_service.agree(deal, party="investor", actor=i, key=term.key, version=term.version)


def fill_required(deal: Any, f: Any, i: Any, over: dict[str, Any] | None = None) -> None:
    for key, value in {**REQUIRED, **(over or {})}.items():
        confirm(deal, f, i, put(deal, f, key, value))


def forms(number: int) -> list[str]:
    return [str(number), f"{number:,}", f"{number}.00", f"{number:,}.00"]


def scan_for(numbers: list[int], *payloads: Any) -> None:
    """Fail when any payload mentions one of the numbers in any common format."""
    blob = " ".join(p if isinstance(p, str) else json.dumps(p, default=str) for p in payloads)
    for number in numbers:
        for form in forms(number):
            assert form not in blob, f"{form} leaked"
