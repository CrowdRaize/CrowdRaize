# mypy: ignore-errors
"""FUND-T45 … FUND-T49: the investment platform fee (FUND-F06). docs/12-fund/tests/README.md §4."""

from decimal import Decimal

import pytest

from crowdraise import ledger
from crowdraise.funding import fees, refunds
from crowdraise.funding.models import ContractFeeTerms, FundingPhase
from crowdraise.funding.tests.support import (
    LUMP,
    advance,
    api,
    drain,
    make_contract,
    pay,
    phase,
    phased,
)
from crowdraise.platform import settings_service

pytestmark = pytest.mark.django_db


def fees_url(contract):
    return f"/api/v1/contracts/{contract.pk}/fees"


def set_investor_rate(value):
    settings_service.set("platform_fee_investor_pct", value, actor=None, reason="Fee review for the test.")


def test_fund_t45_rates_frozen_at_pending_signatures(dcc):
    old = make_contract(dcc, fee_rates=None)  # no agreed rates: the live 1.00 / 1.00 apply
    terms = ContractFeeTerms.objects.get(contract=old)
    assert terms.frozen_at is not None and (terms.investor_pct, terms.founder_pct) == (Decimal("1.00"), Decimal("1.00"))
    set_investor_rate("1.50")
    body = api(old.investor).get(fees_url(old)).json()
    assert body["frozen"] is True and body["platform_fee_investor_pct"] == "1.00"
    assert phase(old).investor_fee_minor == 100_000

    new = make_contract(dcc, fee_rates=None, status="DRAFT")
    draft = api(new.investor).get(fees_url(new)).json()
    assert draft["frozen"] is False and draft["platform_fee_investor_pct"] == "1.50"
    new = advance(dcc, new)
    sent = api(new.investor).get(fees_url(new)).json()
    assert sent["frozen"] is True and sent["platform_fee_investor_pct"] == "1.50"
    assert phase(new).investor_fee_minor == 150_000
    set_investor_rate("2.00")
    assert api(new.investor).get(fees_url(new)).json()["platform_fee_investor_pct"] == "1.50"


def test_fund_t46_fee_calculators():
    assert fees.fee_at(10_000_000, Decimal("1.00")) == 100_000
    assert fees.fee_at(3_333_333, Decimal("1.50")) == 50_000  # 49,999.995 half up
    assert fees.fee_at(3_333, Decimal("1.50")) == 50  # 49.995 half up
    plan = fees.preview(9_999_999, phase_amounts=[3_333_333, 3_333_333, 3_333_333])
    assert [p["fee_minor"] for p in plan["per_phase"]] == [33_333, 33_333, 33_333]
    assert plan["investor_fees_minor"] == 99_999
    with pytest.raises(ValueError):
        fees.fee_at(0, Decimal("1.00"))


def test_fund_t47_investor_fee_refund_partial_then_remainder():
    p = FundingPhase(amount_minor=10_000_000, investor_fee_minor=100_000, refunded_minor=0, fee_refunded_minor=0)
    first = fees.investor_fee_refund(p, 4_000_000)
    assert first == 40_000
    p.refunded_minor, p.fee_refunded_minor = 4_000_000, first
    assert fees.investor_fee_refund(p, 6_000_000) == 60_000
    odd = FundingPhase(amount_minor=3_333_333, investor_fee_minor=33_333, refunded_minor=0, fee_refunded_minor=0)
    part = fees.investor_fee_refund(odd, 1_111_111)
    odd.refunded_minor, odd.fee_refunded_minor = 1_111_111, part
    assert part + fees.investor_fee_refund(odd, 2_222_222) == 33_333  # the last refund returns exactly the rest
    with pytest.raises(ValueError):
        fees.investor_fee_refund(odd, 2_222_223)


def test_fund_t48_fee_breakdown_over_a_contract_life(dcc, admin, stranger):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000), status="DRAFT", open_all=False)
    draft = api(contract.founder).get(fees_url(contract)).json()
    assert draft["frozen"] is False
    assert [(p["seq"], p["fee_minor"], p["status"]) for p in draft["per_phase"]] == [
        (1, 40_000, "planned"),
        (2, 60_000, "planned"),
    ]
    assert draft["investor_fees_minor"] == 100_000 and draft["investor_fees_paid_minor"] == 0
    assert draft["per_milestone"] == [
        {"seq": 1, "release_amount_minor": 10_000_000, "fee_minor": 100_000, "net_to_founder_minor": 9_900_000}
    ]

    contract = advance(dcc, contract)
    frozen = api(contract.investor).get(fees_url(contract)).json()
    assert frozen["frozen"] is True and [p["status"] for p in frozen["per_phase"]] == ["instructions_sent", "scheduled"]

    pay(dcc, contract, 1)
    paid = api(contract.investor).get(fees_url(contract)).json()
    assert paid["investor_fees_paid_minor"] == 40_000 and paid["investor_fees_refunded_minor"] == 0

    with dcc(execute=True):
        refunds.refund_amount(contract, 1_000_000, "admin", idempotency_key="t48")
    drain(dcc)
    after = api(contract.investor).get(fees_url(contract)).json()
    assert after["investor_fees_paid_minor"] == 40_000 and after["investor_fees_refunded_minor"] == 10_000
    assert after["founder_fees_taken_minor"] == 0
    hidden = api(stranger).get(fees_url(contract))
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")


def test_fund_t49_preview_and_collected(dcc):
    plan = fees.preview(10_000_001, phase_amounts=[5_000_001, 5_000_000], release_amounts=[2_500_050, 7_499_951])
    assert [p["fee_minor"] for p in plan["per_phase"]] == [50_000, 50_000]
    assert [m["fee_minor"] for m in plan["per_milestone"]] == [25_001, 75_000]  # 25,000.5 and 74,999.51 half up
    assert plan["per_milestone"][0]["net_to_founder_minor"] == 2_500_050 - 25_001
    assert plan["founder_fees_minor"] == 100_001  # per release, not on the total

    contract = make_contract(dcc, {**LUMP})
    pay(dcc, contract)
    taken = fees.collected(contract)
    platform = ledger.account("platform_fees", ("platform", None))
    assert taken.investor_minor == ledger.sum_postings(platform, contract_id=contract.pk) == 100_000
    assert taken.founder_minor == 0 and taken.investor_refunded_minor == 0
