# mypy: ignore-errors
"""DASH-F06 checks: recipients, coalescing, cache cleared before the push."""

import pytest
from django.core.cache import cache
from django.db import transaction

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import UserFactory
from crowdraise.contracts.models import Contract
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.dashboards import push, recipients
from crowdraise.dashboards.sections import EVENT_SECTIONS
from crowdraise.events import emit
from crowdraise.events.testing import drain
from crowdraise.platform import rt

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(rt, "publish", lambda channel, type, data: out.append((channel, type, data)))
    return out


def _contract():
    deal = agreed_deal()
    with transaction.atomic():
        emit("deal.agreed", {"deal_id": str(deal.pk), "summary_version": 1})
    drain()
    return Contract.objects.get(deal=deal)


def test_dash_f06_section_map_covers_the_documented_events():
    assert EVENT_SECTIONS["contract.state_changed"] == (
        "metrics",
        "startups",
        "contracts",
        "milestones",
        "investments",
        "activity",
    )
    assert EVENT_SECTIONS["payout.sent"] == ("activity",) and len(EVENT_SECTIONS) == 28


def test_dash_f06_recipients_only_active_founders_and_investors():
    contract = _contract()
    payload = {"contract_id": str(contract.pk)}
    assert recipients.users_for("contract.state_changed", payload) == {contract.founder_id, contract.investor_id}
    assert recipients.users_for("deal.created", {"deal_id": str(contract.deal_id)}) == {
        contract.founder_id,
        contract.investor_id,
    }
    assert recipients.users_for("startup.updated", {"startup_id": str(contract.startup_id)}) == {contract.founder_id}
    assert recipients.users_for("progress.updated", {"startup_id": str(contract.startup_id)}) == {
        contract.founder_id,
        contract.investor_id,
    }
    assert recipients.users_for("contract.state_changed", {"nothing": 1}) == set()
    from crowdraise.accounts.models import User

    User.objects.filter(pk=contract.investor_id).update(status="suspended")
    assert recipients.users_for("contract.state_changed", payload) == {contract.founder_id}


def test_dash_f06_burst_is_coalesced_and_cache_cleared_first(sent, monkeypatch):
    from crowdraise.dashboards import tasks

    contract = _contract()
    user = contract.founder
    client = client_for(user)
    scheduled = []
    monkeypatch.setattr(tasks.flush_invalidate, "apply_async", lambda **kw: scheduled.append(kw))
    client.get(f"{API}/dashboards/founder")
    sent.clear()
    assert cache.get(f"dash:founder:{user.pk}") is not None
    push._redis().delete(f"dash:flush:{user.pk}", f"dash:pending:{user.pk}")
    for sections in (["metrics"], ["contracts", "metrics"], ["activity"]):
        push.invalidate([user.pk], sections)
    assert cache.get(f"dash:founder:{user.pk}") is None and len(scheduled) == 1
    assert push.flush(user.pk) == 3
    assert sent == [
        (f"dashboard:{user.pk}", "dashboard.invalidate", {"sections": ["activity", "contracts", "metrics"]})
    ]
    assert push.flush(user.pk) == 0 and len(sent) == 1


def test_dash_f06_event_handler_queues_a_push_and_never_raises(monkeypatch):
    contract = _contract()
    seen = []
    monkeypatch.setattr(push, "invalidate", lambda users, sections: seen.append((set(users), tuple(sections))))
    with transaction.atomic():
        emit("contract.state_changed", {"contract_id": str(contract.pk)}, dedupe_key="x1")
    drain()
    assert seen and seen[0][0] == {contract.founder_id, contract.investor_id}
    monkeypatch.setattr(push, "invalidate", lambda *a: 1 / 0)
    with transaction.atomic():
        emit("contract.state_changed", {"contract_id": str(contract.pk)}, dedupe_key="x2")
    drain()
    assert UserFactory(role=Role.FOUNDER)
