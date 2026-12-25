from decimal import Decimal

import pytest

from crowdraise.deals import offers
from crowdraise.deals.tests.helpers import make_deal
from crowdraise.platform.errors import DomainError
from crowdraise.startups.tests.helpers import api


@pytest.mark.parametrize(("cents", "equity"), [(50_000, "0.1"), (2_500_000, "5"), (5_000_000, "10")])
def test_proportional_equity(cents: int, equity: str) -> None:
    assert offers.calculate_equity(cents, 5_000_000, Decimal("10")) == Decimal(equity)


@pytest.mark.django_db
def test_offer_validation_and_stale_actions() -> None:
    founder, investor, deal = make_deal()
    deal.startup.funding_ask_minor = 5_000_000
    deal.startup.equity_offered_pct = Decimal("10")
    deal.startup.save()
    client = api(investor)
    base = f"/api/v1/deals/{deal.pk}"
    early = client.post(base + "/finalize", {}, format="json")
    assert early.status_code in (409, 422)
    deal.refresh_from_db()
    assert deal.contract_id is None
    for invalid in [0, -100]:
        with pytest.raises(DomainError, match="Investment amount"):
            offers.submit_offer(investor, deal, investment_amount_minor=invalid)
    with pytest.raises(DomainError, match="Investment amount"):
        offers.submit_offer(investor, deal, investment_amount_minor=123.4)  # type: ignore[arg-type]
    # The supported monetary range (not the funding ask) caps the amount.
    active = offers.submit_offer(investor, deal, investment_amount_minor=6_000_000)
    assert active.equity_pct == Decimal("12")
    offers.respond_offer(founder, deal, active.pk, action="accept")
    with pytest.raises(DomainError) as stale:
        offers.respond_offer(founder, deal, active.pk, action="accept")
    assert stale.value.code == "offer_not_pending"
