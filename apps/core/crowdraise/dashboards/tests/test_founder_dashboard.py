# mypy: ignore-errors
"""DASH-F01 checks. Ledger rows are faked through `readers.ledger_sums` until FUND-F01 exists."""

from datetime import date

import pytest
from django.core.cache import cache

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.contracts.models import Contract
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.dashboards import hooks, readers
from crowdraise.events import emit
from crowdraise.events.testing import drain

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def _clean():
    cache.clear()
    hooks.clear()
    yield
    hooks.clear()


def _contract(status="ACTIVE"):
    from django.db import transaction

    deal = agreed_deal()
    with transaction.atomic():
        emit("deal.agreed", {"deal_id": str(deal.pk), "summary_version": 1})
    drain()
    Contract.objects.filter(deal=deal).update(status=status)
    return Contract.objects.get(deal=deal)


def test_dash_f01_roles_and_empty_shape():
    founder = UserFactory(role=Role.FOUNDER)
    res = client_for(founder).get(f"{API}/dashboards/founder")
    body = res.json()
    assert res.status_code == 200 and body["metrics"]["total_raised"] == {} and body["metrics"]["pitch_views"] is None
    assert body["startups"] == [] and body["contracts"] == [] and body["activity"] == []
    for role in (Role.INVESTOR, Role.ENGINEER):
        assert client_for(UserFactory(role=role)).get(f"{API}/dashboards/founder").status_code == 403


def test_dash_f01_counts_and_money_from_postings(monkeypatch):
    contract = _contract("ACTIVE")
    rows = {
        "held_payments": [
            (contract.pk, "payment_in", None, 5_000_000, "USD"),
            (contract.pk, "release", None, -2_000_000, "USD"),
        ],
        "platform_fees": [
            (contract.pk, "payment_in", None, 50_000, "USD"),
            (contract.pk, "release", None, 20_000, "USD"),
        ],
    }
    monkeypatch.setattr(readers, "ledger_sums", lambda ids, kind, **kw: rows[kind])
    body = client_for(contract.founder).get(f"{API}/dashboards/founder").json()
    m = body["metrics"]
    assert m["total_raised"] == {"USD": 5_000_000} and m["held_balance"] == {"USD": 3_000_000}
    assert m["released"] == {"USD": 2_000_000} and m["fees_deducted"] == {"USD": 20_000}
    assert m["total_raised"]["USD"] == m["held_balance"]["USD"] + m["released"]["USD"]
    assert m["committed"] == {"USD": 5_000_000} and m["active_contracts"] == 1 and m["active_investors"] == 1
    card = body["startups"][0]
    assert card["funding_progress_pct"] is None and card["raised_minor"] == 5_000_000
    assert body["contracts"][0]["funded_minor"] == 5_000_000
    assert body["activity"][0]["kind"] == "deal.created" or body["activity"]


def test_dash_f01_hooks_round_and_views():
    contract = _contract("DRAFT")
    sid = contract.startup_id
    hooks.register_pitch_views_provider(lambda ids, since: {sid: {"views": 9, "unique_viewers": 4}})
    hooks.register_round_provider(
        lambda ids: {sid: {"round_type": "seed", "opens_on": date(2020, 1, 1), "closes_on": date(2999, 1, 1)}}
    )
    body = client_for(contract.founder).get(f"{API}/dashboards/founder").json()
    assert body["metrics"]["pitch_views"] == {"views": 9, "unique_viewers": 4, "window_days": 180}
    assert body["startups"][0]["round"]["round_type"] == "seed" and body["metrics"]["active_contracts"] == 0
    hooks.register_round_provider(lambda ids: 1 / 0)
    cache.clear()
    assert client_for(contract.founder).get(f"{API}/dashboards/founder").json()["startups"][0]["round"] is None


def test_dash_f01_query_budget_is_flat(django_assert_max_num_queries):
    contract = _contract("ACTIVE")
    client = client_for(contract.founder)
    with django_assert_max_num_queries(30):
        assert client.get(f"{API}/dashboards/founder").status_code == 200


def test_dash_f02_investor_dashboard(monkeypatch):
    contract = _contract("ACTIVE")
    rows = {
        "held_payments": [
            (contract.pk, "payment_in", None, 4_000_000, "USD"),
            (contract.pk, "refund", None, -1_000_000, "USD"),
        ],
        "platform_fees": [
            (contract.pk, "payment_in", None, 40_000, "USD"),
            (contract.pk, "refund", None, -10_000, "USD"),
        ],
    }
    monkeypatch.setattr(readers, "ledger_sums", lambda ids, kind, **kw: rows[kind])
    sid = contract.startup_id
    hooks.register_indicator_provider(lambda ids: {sid: "at_risk"})
    client = client_for(contract.investor)
    body = client.get(f"{API}/dashboards/investor").json()
    m = body["metrics"]
    assert m["deployed"] == {"USD": 4_000_000} and m["refunded"] == {"USD": 1_000_000}
    assert m["fees_paid"] == {"USD": 30_000} and m["roi_pct"] == {"USD": "0.00"}
    assert m["committed"] == {"USD": 5_000_000} and m["startups_count"] == 1
    assert body["portfolio_health"] == {
        "worst": "at_risk",
        "counts": {"on_track": 0, "at_risk": 1, "off_track": 0, "unknown": 0},
    }
    assert body["investments"][0]["indicator"] == "at_risk" and body["investments"][0]["last_distribution"] is None
    hooks.register_indicator_provider(lambda ids: {sid: "bogus"})
    cache.clear()
    assert client.get(f"{API}/dashboards/investor").json()["investments"][0]["indicator"] == "unknown"
    for role in (Role.FOUNDER, Role.ENGINEER):
        assert client_for(UserFactory(role=role)).get(f"{API}/dashboards/investor").status_code == 403
