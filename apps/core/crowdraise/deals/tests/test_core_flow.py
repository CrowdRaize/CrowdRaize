# mypy: ignore-errors
# ruff: noqa
"""Lifecycle, messages and terms (NEGO-T01..T45, the high-value subset)."""

import pytest

from crowdraise.deals import services, term_service
from crowdraise.deals.models import Deal, DealMessage, Term
from crowdraise.deals.status import ALLOWED, transition
from crowdraise.platform.errors import DomainError
from crowdraise.startups.tests.helpers import api, founder, investor

from .helpers import API, confirm, make_deal, put

pytestmark = pytest.mark.django_db


def test_nego_t01_t02_create_idempotent():
    f, i, deal = make_deal()
    again, created = services.create_or_get(i, deal.startup_id)
    assert again.pk == deal.pk and created is False and deal.status == "open"


def test_nego_t04_t05_roles_and_outsiders():
    f, i, deal = make_deal()
    assert api(founder()).post(API[:-1], {"startup_id": str(deal.startup_id)}, format="json").status_code == 403
    outsider = api(investor())
    for path in ("", "/messages", "/terms"):
        assert outsider.get(f"{API}{deal.pk}{path}").status_code == 404


def test_nego_t08_status_machine_every_pair():
    f, i, deal = make_deal()
    every = ["open", "summary_pending", "agreed", "contracting", "contracted", "abandoned"]
    for src in every:
        for dst in every:
            Deal.objects.filter(pk=deal.pk).update(status=src)
            deal.refresh_from_db()
            if dst in ALLOWED[src]:
                assert transition(deal, dst).status == dst
            else:
                with pytest.raises(DomainError) as exc:
                    transition(deal, dst)
                assert exc.value.code == "illegal_transition"


def test_nego_t12_t13_t17_messages():
    f, i, deal = make_deal()
    cf = api(f)
    cid = "8c6f0a3e-4c1d-4f55-9a52-0f6b0a1d2e01"
    first = cf.post(f"{API}{deal.pk}/messages", {"body": "hello", "client_id": cid}, format="json")
    again = cf.post(f"{API}{deal.pk}/messages", {"body": "hello", "client_id": cid}, format="json")
    assert (first.status_code, again.status_code) == (201, 200) and first.json()["id"] == again.json()["id"]
    assert (
        cf.post(f"{API}{deal.pk}/messages", {"body": "", "client_id": cid[:-1] + "2"}, format="json").status_code == 400
    )
    for n in range(2, 51):
        from crowdraise.deals import messages

        messages.append(deal.pk, sender=f, sender_kind="founder", body=f"m{n}", meta={})
    assert list(DealMessage.objects.filter(deal=deal).order_by("seq").values_list("seq", flat=True)) == list(
        range(1, 51)
    )
    Deal.objects.filter(pk=deal.pk).update(status="abandoned")
    r = cf.post(f"{API}{deal.pk}/messages", {"body": "x", "client_id": cid[:-1] + "3"}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "deal_read_only"


def test_nego_t18_messages_immutable():
    f, i, deal = make_deal()
    m = DealMessage.objects.create(deal=deal, seq=1, sender=f, sender_kind="founder", body="a")
    m.body = "b"
    with pytest.raises(Exception):
        m.save()
    with pytest.raises(Exception):
        m.delete()


def test_nego_t35_t36_t41_t43_term_versions_and_confirmation():
    f, i, deal = make_deal()
    put(deal, f, "instrument", "equity")
    t = put(deal, f, "equity_pct", 10)
    assert t.version == 1 and t.state == "pending"
    with pytest.raises(Exception):  # existing term needs base_version
        term_service.propose_or_change(
            deal, key="equity_pct", value=11, base_version=None, proposed_by="investor", actor=i
        )
    with pytest.raises(DomainError) as stale:
        term_service.propose_or_change(
            deal, key="equity_pct", value=11, base_version=9, proposed_by="investor", actor=i
        )
    assert stale.value.code == "version_conflict"
    same, _ = term_service.propose_or_change(
        deal, key="equity_pct", value=10, base_version=1, proposed_by="investor", actor=i
    )
    assert same.version == 1
    changed, _ = term_service.propose_or_change(
        deal, key="equity_pct", value=12.5, base_version=1, proposed_by="investor", actor=i
    )
    assert changed.version == 2 and changed.value == "12.50" and changed.state == "under_discussion"
    with pytest.raises(DomainError) as unknown:
        term_service.agree(deal, party="founder", actor=f, key="nope", version=1)
    assert unknown.value.code == "not_found"
    term_service.agree(deal, party="founder", actor=f, key="equity_pct", version=2)
    term_service.agree(deal, party="founder", actor=f, key="equity_pct", version=2)  # repeat is fine
    term_service.agree(deal, party="investor", actor=i, key="equity_pct", version=2)
    t = Term.objects.get(deal=deal, key="equity_pct")
    assert t.state == "confirmed" and t.discussion_count == 0
    after, _ = term_service.propose_or_change(
        deal, key="equity_pct", value=13, base_version=2, proposed_by="founder", actor=f
    )
    assert after.version == 3 and after.state == "under_discussion" and after.investor_agreed_version is None
    with pytest.raises(DomainError) as old:
        term_service.agree(deal, party="investor", actor=i, key="equity_pct", version=2)
    assert old.value.code == "version_conflict"


@pytest.mark.parametrize(
    "key,value",
    [("equity_pct", 0), ("equity_pct", 101), ("equity_pct", 12.345), ("currency", "EUR"), ("cooling_off_days", -1),
     ("cooling_off_days", 91), ("governing_law", "XX"), ("board_seat", "yes"), ("investment_amount", float("nan"))],
)  # fmt: skip
def test_nego_t34_invalid_values(key, value):
    f, i, deal = make_deal()
    with pytest.raises(DomainError) as exc:
        put(deal, f, key, value)
    assert exc.value.code == "term_invalid"


def test_nego_t37_template_only_filter():
    f, i, deal = make_deal()
    with pytest.raises(DomainError) as exc:
        put(deal, f, "equity_pct", 10) if False else put(deal, f, "other_terms", ["x"])
    assert exc.value.code == "term_not_in_template"


def test_nego_t40_locked_deal_blocks_terms():
    f, i, deal = make_deal()
    put(deal, f, "instrument", "equity")
    t = put(deal, f, "equity_pct", 10)
    Deal.objects.filter(pk=deal.pk).update(status="agreed")
    deal.refresh_from_db()
    with pytest.raises(DomainError) as exc:
        term_service.agree(deal, party="founder", actor=f, key="equity_pct", version=1)
    assert exc.value.code == "deal_locked"


def test_nego_deal_detail_has_summary_flag():
    f, i, deal = make_deal()
    c = api(i)
    assert c.get(f"{API}{deal.pk}").json()["has_summary"] is False
    from crowdraise.deals.models import DealSummary

    DealSummary.objects.create(deal=deal, version=1, source_hash="h", created_by_party="investor")
    assert c.get(f"{API}{deal.pk}").json()["has_summary"] is True
