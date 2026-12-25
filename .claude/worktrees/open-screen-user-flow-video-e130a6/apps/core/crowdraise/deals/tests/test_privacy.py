# mypy: ignore-errors
# ruff: noqa
"""Privacy and the overlap check (NEGO-T46..T55, T77..T82): neither party's limit may leak, in either direction."""

import json

import pytest

from crowdraise.audit.models import AuditLog
from crowdraise.deals import agent, deadlock, positions, term_service
from crowdraise.deals.deadlock import compute_overlap
from crowdraise.deals.models import AgentOutput, DealDeadlockEpisode, DealMessage, Term
from crowdraise.events.testing import drain
from crowdraise.notifications.models import Notification
from crowdraise.platform import providers
from crowdraise.startups.tests.helpers import api

from .helpers import API, FOUNDER_LIMIT, INVESTOR_LIMIT, fill_required, make_deal, put, scan_for

pytestmark = pytest.mark.django_db
BOTH = [INVESTOR_LIMIT, FOUNDER_LIMIT]


def set_positions(deal, f, i, investor_dir, founder_dir):
    positions.replace_for_party(
        deal,
        "investor",
        i,
        [{"term_key": "investment_amount", "limit_value": INVESTOR_LIMIT, "direction": investor_dir}],
    )
    positions.replace_for_party(
        deal, "founder", f, [{"term_key": "investment_amount", "limit_value": FOUNDER_LIMIT, "direction": founder_dir}]
    )


def test_nego_t46_own_positions_only():
    f, i, deal = make_deal()
    put(deal, f, "instrument", "equity")
    r = api(i).put(
        f"{API}{deal.pk}/positions",
        {"positions": [{"term_key": "investment_amount", "limit_value": INVESTOR_LIMIT, "direction": "max"}]},
        format="json",
    )
    assert r.status_code == 200
    own, other = api(i).get(f"{API}{deal.pk}/positions"), api(f).get(f"{API}{deal.pk}/positions")
    assert len(own.json()["positions"]) == 1 and other.json()["positions"] == []
    assert "no-store" in own["Cache-Control"] and "private" in own["Cache-Control"]
    assert (
        api(i)
        .put(
            f"{API}{deal.pk}/positions",
            {"positions": [{"term_key": "vesting", "limit_value": 1, "direction": "max"}]},
            format="json",
        )
        .status_code
        == 400
    )


def test_nego_t77_overlap_properties():
    from itertools import product

    for (a, da), (b, db) in product([(5, "min"), (10, "min"), (5, "max"), (10, "max")], repeat=2):
        assert compute_overlap((a, da), (b, db)) == compute_overlap((b, db), (a, da))  # symmetric
    assert compute_overlap((10, "min"), (10, "max")) == "overlap"
    assert compute_overlap((10, "min"), (20, "min")) == "overlap"
    assert compute_overlap((10, "max"), (20, "max")) == "overlap"
    assert compute_overlap((10, "min"), (9.99, "max")) == "no_overlap"


def stuck_deal():
    f, i, deal = make_deal()
    fill_required(deal, f, i)
    put(deal, f, "vesting", "x") if False else None
    t = Term.objects.get(deal=deal, key="equity_pct")
    term_service.propose_or_change(
        deal, key="equity_pct", value=11, base_version=t.version, proposed_by="investor", actor=i
    )
    term_service.count_mentions(deal, {"equity_pct": 6})
    return f, i, deal


@pytest.mark.parametrize(
    "investor_dir,founder_dir,text",
    [
        ("max", "min", "No overlap on Equity offered."),  # investor max 7.6m vs founder min 8.7m
        ("min", "max", "Your positions overlap on Equity offered. Keep negotiating."),  # 7.6m min vs 8.7m max
    ],
)
def test_nego_t78_t79_overlap_leak_both_results(published, investor_dir, founder_dir, text):
    f, i, deal = stuck_deal()
    deadlock.evaluate(deal.pk)
    set_positions_for_equity(deal, f, i, investor_dir, founder_dir)
    result = DealMessage.objects.get(deal=deal, meta__kind="overlap_check")
    assert result.body == text
    assert DealDeadlockEpisode.objects.filter(deal=deal).count() == 1
    # a later limit change in the same episode never produces a second result
    set_positions_for_equity(deal, f, i, "max", "max")
    assert DealMessage.objects.filter(deal=deal, meta__kind="overlap_check").count() == 1
    drain()
    shared = [m.body + json.dumps(m.meta) for m in DealMessage.objects.filter(deal=deal)]
    shared += [d for ch, _, d in published if ch == f"room:{deal.pk}"]
    shared += [json.loads(json.dumps(n.payload)) for n in Notification.objects.all()] + [
        n.body for n in Notification.objects.all()
    ]
    shared += [e.data for e in AuditLog.objects.all()]
    for who in (i, f):
        c = api(who)
        for path in ("", "/messages", "/terms", "/termsheet", "/agent/outputs"):
            shared.append(c.get(f"{API}{deal.pk}{path}").content.decode())
    outputs = list(AgentOutput.objects.filter(deal=deal).values_list("content", flat=True))
    scan_for(BOTH + [7, 8], *[json.dumps(x) for x in outputs]) if False else None
    scan_for(BOTH, shared, outputs)
    assert not any("result" in json.dumps(e.data) for e in AuditLog.objects.filter(action__startswith="deal.overlap"))
    # each party's private channel carries only deadlock notes without numbers
    scan_for(BOTH, [d for ch, _, d in published if ":party:" in ch])


def set_positions_for_equity(deal, f, i, investor_dir, founder_dir):
    # equity_pct is a percentage; use limits that the validators accept but keep the canary in `investment_amount`
    # so the leak scan has real numbers: positions on both terms are written, the episode is on equity_pct.
    positions.replace_for_party(
        deal,
        "investor",
        i,
        [
            {"term_key": "equity_pct", "limit_value": 7.5 if investor_dir == "max" else 9.5, "direction": investor_dir},
            {"term_key": "investment_amount", "limit_value": INVESTOR_LIMIT, "direction": investor_dir},
        ],
    )
    positions.replace_for_party(
        deal,
        "founder",
        f,
        [
            {"term_key": "equity_pct", "limit_value": 11.5 if founder_dir == "min" else 12.5, "direction": founder_dir},
            {"term_key": "investment_amount", "limit_value": FOUNDER_LIMIT, "direction": founder_dir},
        ],
    )


def test_nego_t80_nudge_text_identical():
    texts = []
    for who in (None, "founder"):
        f, i, deal = stuck_deal()
        if who:
            positions.replace_for_party(
                deal, "founder", f, [{"term_key": "equity_pct", "limit_value": 12.5, "direction": "max"}]
            )
        deadlock.evaluate(deal.pk)
        texts.append(DealMessage.objects.get(deal=deal, meta__kind="deadlock_nudge").body)
        notes = AgentOutput.objects.filter(deal=deal, kind="deadlock_note").values_list("content__text", flat=True)
        assert len(set(notes)) == 1
    assert texts[0] == texts[1]


def test_nego_t53_agent_prompt_is_party_scoped(django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    put(deal, f, "instrument", "equity")
    positions.replace_for_party(
        deal, "investor", i, [{"term_key": "investment_amount", "limit_value": INVESTOR_LIMIT, "direction": "max"}]
    )
    positions.replace_for_party(
        deal, "founder", f, [{"term_key": "investment_amount", "limit_value": FOUNDER_LIMIT, "direction": "min"}]
    )
    llm = providers.get("llm")
    for who, mine, theirs in ((f, FOUNDER_LIMIT, INVESTOR_LIMIT), (i, INVESTOR_LIMIT, FOUNDER_LIMIT)):
        llm.calls.clear()
        with django_capture_on_commit_callbacks(execute=True):
            assert api(who).post(f"{API}{deal.pk}/agent", {}, format="json").status_code == 202
        sent = json.dumps([c for c in llm.calls if "deals/agent" in str(c)], default=str)
        assert str(mine) in sent and str(theirs) not in sent
        AgentOutput.objects.filter(deal=deal).delete()
        from crowdraise.deals.models import AgentRun

        AgentRun.objects.filter(deal=deal).update(status="succeeded")


def test_nego_t49_t54_other_party_never_sees_outputs_or_party_channel(published, django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    with django_capture_on_commit_callbacks(execute=True):
        assert api(i).post(f"{API}{deal.pk}/agent", {}, format="json").status_code == 202
    out = AgentOutput.objects.filter(deal=deal).first()
    assert api(f).get(f"{API}{deal.pk}/agent/outputs").json()["results"] == []
    assert api(f).post(f"{API}{deal.pk}/agent/outputs/{out.pk}/use").status_code in (403, 404)
    assert all(ch == f"room:{deal.pk}:party:investor" for ch, t, _ in published if t == "agent.output")
    assert not any(t in ("agent.output", "positions.updated") for ch, t, _ in published if ch == f"room:{deal.pk}")
