# mypy: ignore-errors
"""Shared helpers for the contracts tests: an agreed deal with a confirmed summary, and signed-in clients."""

from typing import Any

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.conftest import make_api
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.deals.models import Deal, DealStatus, DealSummary
from crowdraise.startups.models import Startup

API = "/api/v1"
TERMS: dict[str, Any] = {
    "instrument": "equity",
    "investment_amount": 5_000_000,
    "funding_mode": "lump_sum",
    "cooling_off_days": 14,
}


def agreed_deal(*, terms: dict[str, Any] | None = None, founder: Any = None, investor: Any = None) -> Deal:
    founder = founder or UserFactory(role=Role.FOUNDER)
    investor = investor or UserFactory(role=Role.INVESTOR)
    startup = Startup.objects.create(
        owner=founder, name="Acme", slug=f"acme-{founder.pk.hex[:8]}", industry="saas", stage="seed"
    )
    deal = Deal.objects.create(startup=startup, founder=founder, investor=investor, status=DealStatus.AGREED)
    DealSummary.objects.create(
        deal=deal,
        version=1,
        status=DealSummary.Status.CONFIRMED,
        terms=terms or dict(TERMS),
        fee_rates={"investor_fee_pct": "1.00", "founder_fee_pct": "1.50"},
        source_hash="h",
        created_by_party="founder",
    )
    return deal


def client_for(user: Any, *, mfa: bool = False) -> Any:
    client = make_api("web")
    if mfa:
        from crowdraise.auth.tests.factories import force_mfa

        force_mfa(client, user)
    else:
        client.force_authenticate(user)
    return client
