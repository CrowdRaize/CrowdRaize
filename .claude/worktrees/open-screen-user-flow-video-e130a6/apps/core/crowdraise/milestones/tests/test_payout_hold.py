# mypy: ignore-errors
"""MILE-T67 … MILE-T73: the hold after a founder's payout-account change (F11)."""

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from crowdraise.funding.tests.support import WEBHOOK
from crowdraise.ledger.models import JournalEntry
from crowdraise.milestones.models import Payout, PayoutAccount, PayoutAccountChange, Release
from crowdraise.milestones.tests.support import (
    active_contract,
    api,
    approve,
    drain,
    make_contract,
    milestone,
    notifications_for,
    run_sweeps,
    submitted,
    terms,
)
from crowdraise.payments.testing import fake_payments
from crowdraise.platform import settings_service
from crowdraise.startups.models import Startup

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _change(dcc, founder, ref="ba_new", last4="4321"):
    account = PayoutAccount.objects.get(user=founder)
    with dcc(execute=True):
        sent = fake_payments.simulate_account_updated(
            account.provider_account_id, external_account_id=ref, bank_last4=last4
        )
    drain(dcc)
    return sent


def test_mile_t67_bank_change_starts_a_hold(dcc):
    contract = active_contract(dcc)
    # a second investor's committed contract with the same founder (FUND's helper names each startup after the
    # founder, so the first one is renamed)
    Startup.objects.filter(owner=contract.founder).update(slug=f"first-{contract.pk.hex[:8]}")
    other = make_contract(dcc, terms(), founder=contract.founder)
    before = timezone.now()
    _change(dcc, contract.founder)
    [change] = PayoutAccountChange.objects.filter(user=contract.founder)
    assert before + timedelta(hours=72) <= change.release_hold_until <= timezone.now() + timedelta(hours=72)
    for investor in (contract.investor, other.investor):
        [note] = notifications_for(investor, "payout_account.changed")
        assert "4321" not in f"{note.body} {note.payload}"
    assert notifications_for(contract.founder, "payout.held").count() == 1


def test_mile_t68_approval_during_the_hold(dcc):
    contract = active_contract(dcc)
    m = submitted(dcc, contract)
    _change(dcc, contract.founder)
    assert approve(dcc, m).status_code == 200
    rel = Release.objects.get(milestone=m)
    assert rel.status == "pending" and rel.waiting_reason == "payout_account_change_hold"
    assert not JournalEntry.objects.filter(contract_id=contract.pk, kind="release").exists()


def test_mile_t69_hold_ends(dcc, time_machine):
    contract = active_contract(dcc)
    m = submitted(dcc, contract)
    _change(dcc, contract.founder)
    assert approve(dcc, m).status_code == 200
    change = PayoutAccountChange.objects.get(user=contract.founder)
    time_machine.move_to(change.release_hold_until + timedelta(minutes=1))
    run_sweeps(dcc)
    run_sweeps(dcc)
    rel = Release.objects.get(milestone=m)
    assert rel.status == "transferred"
    assert Payout.objects.get(release=rel).status == "sent"
    assert notifications_for(contract.founder, "payout.released").count() == 1


def test_mile_t70_second_change_extends_the_hold(dcc, time_machine):
    contract = active_contract(dcc)
    _change(dcc, contract.founder, "ba_first", "1111")
    first = PayoutAccountChange.objects.get(user=contract.founder)
    time_machine.move_to(timezone.now() + timedelta(hours=10))
    _change(dcc, contract.founder, "ba_second", "2222")
    latest = PayoutAccountChange.objects.filter(user=contract.founder).order_by("-release_hold_until").first()
    assert latest.release_hold_until > first.release_hold_until
    body = api(contract.founder).get("/api/v1/payouts/account").json()
    assert body["hold_until"] == latest.release_hold_until.isoformat().replace("+00:00", "Z")
    assert notifications_for(contract.investor, "payout_account.changed").count() == 2


def test_mile_t71_zero_hour_hold(dcc, admin):
    settings_service.set("payout_change_hold_hours", 0, actor=admin, reason="No hold for this test run.")
    contract = active_contract(dcc)
    m = submitted(dcc, contract)
    _change(dcc, contract.founder)
    [change] = PayoutAccountChange.objects.filter(user=contract.founder)
    assert change.released_notified_at is not None
    assert notifications_for(contract.investor, "payout_account.changed").count() == 1
    assert approve(dcc, m).status_code == 200
    assert Release.objects.get(milestone=m).status == "transferred"


def test_mile_t72_replayed_account_update(dcc):
    contract = active_contract(dcc)
    sent = _change(dcc, contract.founder)
    with dcc(execute=True):
        replay = Client().post(WEBHOOK, data=sent.body, content_type="application/json", headers=sent.headers)
    drain(dcc)
    assert replay.status_code == 200 and replay.json() == {"status": "duplicate"}
    assert PayoutAccountChange.objects.filter(user=contract.founder).count() == 1
    assert notifications_for(contract.investor, "payout_account.changed").count() == 1


def test_mile_t73_hold_until_in_responses(dcc, time_machine):
    contract = active_contract(dcc)
    _change(dcc, contract.founder)
    change = PayoutAccountChange.objects.get(user=contract.founder)
    stamp = change.release_hold_until.isoformat().replace("+00:00", "Z")
    assert api(contract.founder).get("/api/v1/payouts/account").json()["hold_until"] == stamp
    rows = api(contract.investor).get(f"/api/v1/contracts/{contract.pk}/milestones").json()["results"]
    assert {row["payout_hold_until"] for row in rows} == {stamp}
    time_machine.move_to(change.release_hold_until + timedelta(minutes=1))
    assert api(contract.founder).get("/api/v1/payouts/account").json()["hold_until"] is None
    rows = api(contract.investor).get(f"/api/v1/contracts/{contract.pk}/milestones").json()["results"]
    assert {row["payout_hold_until"] for row in rows} == {None}
    assert milestone(contract).status == "pending"
