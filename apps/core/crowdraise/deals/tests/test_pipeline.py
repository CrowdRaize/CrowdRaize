# mypy: ignore-errors
# ruff: noqa
"""Checks, orchestrator, term sheet, summary and review (NEGO-T56..T96, the high-value subset)."""

import datetime as dt
import json
from decimal import Decimal

import pytest
from django.utils import timezone

import crowdraise.deals as deals_pkg
from crowdraise.deals import (
    checks,
    deadlock,
    extract,
    messages,
    required,
    review,
    summary,
    tasks,
    term_service,
    termsheet,
)
from crowdraise.deals.constants import FORBIDDEN_WORDING
from crowdraise.deals.models import AgentOutput, AgentRun, Deal, DealMessage, DealSummary, Term
from crowdraise.events.testing import drain
from crowdraise.notifications.models import Notification
from crowdraise.platform import ai, providers, settings_service
from crowdraise.platform.errors import DomainError
from crowdraise.startups.tests.helpers import api, gateway

from .helpers import API, MILESTONES, REQUIRED, confirm, fill_required, make_deal, put

pytestmark = pytest.mark.django_db
P = "/v1/llm/structured"


def say(deal, user, body):
    kind = "investor" if user.pk == deal.investor_id else "founder"
    return messages.append(deal.pk, sender=user, sender_kind=kind, body=body, meta={})


def cand(key, value, seq, conf=0.9):
    return {"term_key": key, "value": value, "confidence": conf, "source_seq": seq}


def script(output):
    providers.get("llm").script(P, gateway(output))


# --- checks (T56, T57) -------------------------------------------------------------------------------------------------


def test_nego_t57_check_ids_unique_and_wording_clean():
    ids = [c.id for c in checks.CHECKS]
    assert len(ids) == len(set(ids)) == 12
    f, i, deal = make_deal(stage="idea")
    fill_required(deal, f, i, {"equity_pct": 45, "pre_money_valuation": 100_000_000})
    for party in ("founder", "investor"):
        for flag in checks.run_checks(deal, party):
            assert not any(w in json.dumps(flag).lower() for w in FORBIDDEN_WORDING)
    assert "NEGO-C01" in [x["id"] for x in checks.run_checks(deal, "founder")]  # 45% at idea stage


# --- orchestrator extraction (T69..T75) --------------------------------------------------------------------------------


def test_nego_t69_t70_t71_t72_t75_extraction(monkeypatch):
    calls = []
    monkeypatch.setattr(tasks.extract_terms, "apply_async", lambda *a, **k: calls.append(1))
    f, i, deal = make_deal()
    m = say(deal, i, "I can offer 12.5% for 500k")
    script(
        {
            "candidates": [
                cand("instrument", "equity", m.seq),
                cand("equity_pct", 12.5, m.seq),
                cand("investment_amount", 50_000_000, m.seq),
                cand("pre_money_valuation", 1, m.seq, 0.5),
                cand("governing_law", "ZZ", m.seq),
            ],
            "mentions": [{"seq": m.seq, "term_keys": ["equity_pct"]}],
        }
    )
    extract.execute(str(deal.pk))
    deal.refresh_from_db()
    rows = {t.key: t for t in Term.objects.filter(deal=deal)}
    assert set(rows) == {"instrument", "equity_pct", "investment_amount"}  # low confidence and invalid ones dropped
    assert all(t.proposed_by == "orchestrator" and t.founder_agreed_version is None for t in rows.values())
    assert deal.extracted_up_to_seq == m.seq
    note = DealMessage.objects.get(deal=deal, sender_kind="orchestrator")
    assert note.meta["kind"] == "terms_extracted" and "12.5" not in note.body and "500" not in note.body
    assert rows["equity_pct"].discussion_count == 1
    # second mention -> under_discussion; own unagreed proposal updated; human terms untouched
    put(deal, f, "board_seat", True)
    m2 = say(deal, f, "no, 15% and no board seat")
    script(
        {
            "candidates": [cand("equity_pct", 15, m2.seq), cand("board_seat", False, m2.seq)],
            "mentions": [{"seq": m2.seq, "term_keys": ["equity_pct"]}],
        }
    )
    extract.execute(str(deal.pk))
    e = Term.objects.get(deal=deal, key="equity_pct")
    assert e.value == "15.00" and e.state == "under_discussion" and e.discussion_started_at
    assert Term.objects.get(deal=deal, key="board_seat").value is True
    # once a party agrees, or once confirmed, the orchestrator leaves it alone
    term_service.agree(deal, party="founder", actor=f, key="equity_pct", version=e.version)
    m3 = say(deal, i, "20%")
    script({"candidates": [cand("equity_pct", 20, m3.seq)], "mentions": []})
    extract.execute(str(deal.pk))
    assert Term.objects.get(deal=deal, key="equity_pct").value == "15.00"
    # orchestrator and system messages trigger nothing; humans do
    extract.on_message(str(deal.pk), "orchestrator")
    extract.on_message(str(deal.pk), "system")
    assert not calls
    extract.on_message(str(deal.pk), "investor")
    assert calls


def test_nego_t73_t74_extraction_prompt_shared_only_and_failure_keeps_pointer(monkeypatch):
    f, i, deal = make_deal()
    from crowdraise.deals import positions

    positions.replace_for_party(
        deal, "investor", i, [{"term_key": "investment_amount", "limit_value": 7654321, "direction": "max"}]
    )
    m = say(deal, i, "hello there")
    llm = providers.get("llm")
    llm.calls.clear()
    script({"candidates": [], "mentions": []})
    extract.execute(str(deal.pk))
    assert "7654321" not in json.dumps(llm.calls, default=str)
    src = open(extract.__file__).read()
    assert (
        "positions" not in src.replace("positions or", "").split("import")[0]
        and "from crowdraise.deals import agent" not in src
    )

    def boom(*a, **k):
        raise DomainError("ai_unavailable", "x", 503)

    monkeypatch.setattr(ai, "structured", boom)
    m2 = say(deal, i, "more")
    with pytest.raises(extract.ExtractFailed):
        extract.execute(str(deal.pk))
    assert Deal.objects.get(pk=deal.pk).extracted_up_to_seq == m.seq
    Deal.objects.filter(pk=deal.pk).update(status="summary_pending")
    llm.calls.clear()
    monkeypatch.undo()
    extract.execute(str(deal.pk))
    assert not llm.calls  # summary_pending skips extraction


# --- deadlock (T76, T81, T82) ------------------------------------------------------------------------------------------


def test_nego_t76_t81_t82_deadlock_triggers_and_reset():
    f, i, deal = make_deal()
    fill_required(deal, f, i)
    e = Term.objects.get(deal=deal, key="equity_pct")
    term_service.propose_or_change(
        deal, key="equity_pct", value=11, base_version=e.version, proposed_by="investor", actor=i
    )
    term_service.count_mentions(deal, {"equity_pct": 5})
    deadlock.evaluate(deal.pk)
    assert not deal.deadlock_episodes.exists()
    term_service.count_mentions(deal, {"equity_pct": 1})
    deadlock.evaluate(deal.pk)
    assert deal.deadlock_episodes.count() == 1
    assert not deal.deadlock_episodes.filter(term_key="cooling_off_days").exists()  # confirmed terms never
    e = Term.objects.get(deal=deal, key="equity_pct")
    term_service.propose_or_change(
        deal, key="equity_pct", value=12, base_version=e.version, proposed_by="investor", actor=i
    )
    ep = deal.deadlock_episodes.get(number=1)
    e.refresh_from_db()
    assert ep.closed_reason == "value_changed" and Term.objects.get(deal=deal, key="equity_pct").discussion_count == 0
    # time rule
    Term.objects.filter(deal=deal, key="equity_pct").update(
        discussion_started_at=timezone.now() - dt.timedelta(hours=49)
    )
    assert deadlock.scan() == 1 and deal.deadlock_episodes.filter(number=2).exists()
    Deal.objects.filter(pk=deal.pk).update(status="summary_pending")
    Term.objects.filter(deal=deal, key="equity_pct").update(
        discussion_started_at=timezone.now() - dt.timedelta(hours=60)
    )
    deal.deadlock_episodes.update(closed_at=timezone.now(), closed_reason="removed")
    assert deadlock.scan() == 0


# --- term sheet and required rules (T83..T85) --------------------------------------------------------------------------


def test_nego_t83_t85_termsheet_and_required():
    f, i, deal = make_deal()
    sheet = termsheet.build(deal)
    assert sheet["completeness_pct"] == 0 and {it["key"] for s in sheet["sections"] for it in s["items"]} == set(
        required.BASE_REQUIRED
    )
    fill_required(deal, f, i, {"liquidation_preference": 2} if False else None)
    put(deal, f, "liquidation_preference", 2)
    sheet = termsheet.build(deal)
    items = {it["key"]: it for s in sheet["sections"] for it in s["items"]}
    assert sheet["completeness_pct"] == 100 and sheet["open_required_keys"] == []
    assert (
        items["investment_amount"]["value_display"] == "$300,000.00"
        and items["equity_pct"]["value_display"] == "10.00%"
    )
    assert (
        items["liquidation_preference"]["value_display"] == "2.00x"
        and items["governing_law"]["value_display"] == "Delaware"
    )
    assert items["funding_phases"]["value_display"] == "3 phases totalling $300,000.00"
    assert [s["title"] for s in sheet["sections"]][0] == "Parties and instrument"
    assert {**termsheet.build(deal), "generated_at": ""} == {**termsheet.build(deal), "generated_at": ""}
    assert api(i).get(f"{API}{deal.pk}/termsheet").status_code == 200
    assert "valuation_cap|discount_pct" in required.required_keys("safe", None)
    assert "valuation_cap|discount_pct" not in required.missing_required(
        {"instrument": "safe", "discount_pct": "20.00"}
    )
    assert "funding_phases" in required.required_keys("equity", "phased")


# --- summary (T86..T92, T96) -------------------------------------------------------------------------------------------


def test_nego_t86_to_t92_summary_lifecycle(django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    cf, ci = api(f), api(i)
    put(deal, f, "instrument", "equity")
    r = cf.post(f"{API}{deal.pk}/summary")
    assert r.status_code == 422 and r.json()["error"]["code"] == "summary_invalid"
    assert "instrument" in r.json()["error"]["details"]["unconfirmed_required"]
    Term.objects.filter(deal=deal).delete()
    fill_required(deal, f, i)
    script(
        {
            "fields": [
                {"term_key": "vesting", "value": "4 years", "source_seq": 1, "evidence": "e"},
                {"term_key": "equity_pct", "value": 20, "source_seq": 1, "evidence": "e"},
                {"term_key": "pro_rata_rights", "value": "maybe", "source_seq": 1, "evidence": "e"},
            ]
        }
    )
    with django_capture_on_commit_callbacks(execute=True):
        r = cf.post(f"{API}{deal.pk}/summary")
    s1 = r.json()
    assert r.status_code == 201 and s1["ai_fill"] == "ran" and Deal.objects.get(pk=deal.pk).status == "summary_pending"
    assert (
        s1["term_sources"]["vesting"] == "ai_extracted" and s1["ai_generated"] and "pro_rata_rights" not in s1["terms"]
    )
    assert s1["conflicts"][0]["term_key"] == "equity_pct" and s1["terms"]["equity_pct"] == "10.00"
    fees = s1["fees"]  # 1.00% each: exact, half-up, and the founder's fee plus net equals the release
    assert [p["investor_fee_minor"] for p in fees["payments"]] == [100_000] * 3
    assert all(r_["founder_fee_minor"] + r_["net_minor"] == r_["release_amount_minor"] for r_ in fees["releases"])
    drain()
    assert Notification.objects.filter(type="deal.summary_ready").count() == 2
    again = cf.post(f"{API}{deal.pk}/summary")
    assert again.status_code == 200 and again.json()["version"] == 1
    # a term change withdraws the draft and reopens the deal
    t = Term.objects.get(deal=deal, key="cooling_off_days")
    term_service.propose_or_change(
        deal, key="cooling_off_days", value=15, base_version=t.version, proposed_by="investor", actor=i
    )
    assert Deal.objects.get(pk=deal.pk).status == "open"
    assert DealSummary.objects.get(deal=deal, version=1).superseded_reason == "terms_changed"
    confirm(deal, f, i, Term.objects.get(deal=deal, key="cooling_off_days"))
    settings_service.set("platform_fee_investor_pct", "2.00", actor=None, reason="raise the investor fee for a test")

    def down(*a, **k):
        raise DomainError("ai_unavailable", "x", 503)

    orig = ai.structured
    ai.structured = lambda task, *a, **k: down() if task == "deal_summary_extract" else orig(task, *a, **k)
    try:
        with django_capture_on_commit_callbacks(execute=True):
            r = ci.post(f"{API}{deal.pk}/summary")
    finally:
        ai.structured = orig
    assert (
        r.status_code == 201
        and r.json()["ai_fill"] == "skipped"
        and r.json()["fee_rates"]["investor_fee_pct"] == "2.00"
    )
    assert (
        DealSummary.objects.get(deal=deal, version=1).fee_rates["investor_fee_pct"] == "1.00"
    )  # older keeps its rates
    # confirm: stale 409, one party then both, repeat 200
    assert cf.post(f"{API}{deal.pk}/summary/1/confirm").status_code == 409
    assert cf.post(f"{API}{deal.pk}/summary/2/confirm").json()["my_confirmed"] is True
    assert cf.post(f"{API}{deal.pk}/summary/2/confirm").status_code == 200
    assert Deal.objects.get(pk=deal.pk).status == "summary_pending"
    assert ci.post(f"{API}{deal.pk}/summary/2/confirm").json()["status"] == "confirmed"
    assert Deal.objects.get(pk=deal.pk).status == "agreed" and deals_pkg.confirmed_summary(deal).version == 2
    drain()
    assert Notification.objects.filter(type="deal.summary_confirmed").count() == 2
    deals_pkg.reopen_for_changes(Deal.objects.get(pk=deal.pk), actor=f, reason="x")
    assert (
        DealSummary.objects.get(deal=deal, version=2).superseded_reason == "reopened"
        and deals_pkg.confirmed_summary(deal) is None
    )


def test_nego_t91_t92_request_changes_and_daily_cap(django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    fill_required(deal, f, i)
    script({"fields": []})
    cf, ci = api(f), api(i)
    with django_capture_on_commit_callbacks(execute=True):
        assert cf.post(f"{API}{deal.pk}/summary").status_code == 201
    assert ci.post(f"{API}{deal.pk}/summary/1/request-changes", {"message": "short"}, format="json").status_code == 400
    r = ci.post(
        f"{API}{deal.pk}/summary/1/request-changes", {"message": "Please reword the milestones."}, format="json"
    )
    assert r.status_code == 200 and Deal.objects.get(pk=deal.pk).status == "open"
    assert DealMessage.objects.filter(deal=deal, meta__kind="changes_requested").exists()
    for n in range(9):
        t = Term.objects.get(deal=deal, key="cooling_off_days")
        term_service.propose_or_change(
            deal, key="cooling_off_days", value=20 + n, base_version=t.version, proposed_by="investor", actor=i
        )
        confirm(deal, f, i, Term.objects.get(deal=deal, key="cooling_off_days"))
        with django_capture_on_commit_callbacks(execute=True):
            assert cf.post(f"{API}{deal.pk}/summary").status_code == 201
    t = Term.objects.get(deal=deal, key="cooling_off_days")
    term_service.propose_or_change(
        deal, key="cooling_off_days", value=60, base_version=t.version, proposed_by="investor", actor=i
    )
    confirm(deal, f, i, Term.objects.get(deal=deal, key="cooling_off_days"))
    r = cf.post(f"{API}{deal.pk}/summary")
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


# --- review (T93..T95) -------------------------------------------------------------------------------------------------


def test_nego_t93_blocking_rules_block_confirm(django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    fill_required(deal, f, i, {"milestones": [MILESTONES[0], {**MILESTONES[1], "release_amount": 10_000_000}]})
    script({"fields": []})
    providers.get("llm").script(
        P,
        gateway(
            {
                "findings": [
                    {"severity": "medium", "message": "Check the milestone wording.", "term_keys": ["milestones"]}
                ]
            }
        ),
    )
    with django_capture_on_commit_callbacks(execute=True):
        body = api(f).post(f"{API}{deal.pk}/summary").json()
    findings = api(f).get(f"{API}{deal.pk}/summary").json()["review_findings"]
    assert findings[0]["id"] == "NEGO-R03" and findings[0]["blocking"]
    assert api(i).get(f"{API}{deal.pk}/summary").json()["review_findings"] == findings
    assert all(not x["blocking"] and x["ai_generated"] for x in findings if x["source"] == "llm")
    r = api(f).post(f"{API}{deal.pk}/summary/1/confirm")
    assert r.status_code == 422 and r.json()["error"]["code"] == "summary_invalid"


def test_nego_t94_llm_review_guard_and_failures(django_capture_on_commit_callbacks, monkeypatch):
    f, i, deal = make_deal()
    fill_required(deal, f, i)
    cf = api(f)
    monkeypatch.setattr(tasks.review_llm, "apply_async", lambda args, **k: None)
    script({"fields": []})
    with django_capture_on_commit_callbacks(execute=True):
        cf.post(f"{API}{deal.pk}/summary")
    r = cf.post(f"{API}{deal.pk}/summary/1/confirm")
    assert r.status_code == 409 and r.json()["error"]["code"] == "review_pending"
    row = DealSummary.objects.get(deal=deal)
    orig = ai.structured
    ai.structured = lambda *a, **k: (_ for _ in ()).throw(DomainError("ai_unavailable", "x", 503))
    try:
        review.run_llm(str(row.pk))
    finally:
        ai.structured = orig
    assert DealSummary.objects.get(pk=row.pk).review_status == "llm_unavailable"
    assert cf.post(f"{API}{deal.pk}/summary/1/confirm").status_code == 200  # the outage never blocks confirmation
    # forbidden wording dropped; `high` severity rejected by the schema (retry, then unavailable)
    assert (
        review._clean(
            [
                {"severity": "medium", "message": "You should invest now.", "term_keys": []},
                {"severity": "low", "message": "Looks consistent.", "term_keys": []},
            ]
        )[0]["message"]
        == "Looks consistent."
    )
    DealSummary.objects.filter(pk=row.pk).update(review_status="pending")
    script({"findings": [{"severity": "high", "message": "Bad.", "term_keys": []}]})
    review.run_llm(str(row.pk))
    assert DealSummary.objects.get(pk=row.pk).review_status == "llm_unavailable"


def test_nego_t93_t95_r05_clears_after_removal_and_r08_r09_r10(django_capture_on_commit_callbacks):
    f, i, deal = make_deal()
    fill_required(deal, f, i)
    t = Term.objects.get(deal=deal, key="instrument")
    term_service.propose_or_change(
        deal, key="instrument", value="safe", base_version=t.version, proposed_by="founder", actor=f
    )
    confirm(deal, f, i, Term.objects.get(deal=deal, key="instrument"))
    confirm(deal, f, i, put(deal, f, "valuation_cap", 500_000_000))
    put(deal, f, "discount_pct", 20)
    script({"fields": []})
    providers.get("llm").script(P, gateway({"findings": []}))
    with django_capture_on_commit_callbacks(execute=True):
        body = api(f).post(f"{API}{deal.pk}/summary").json()
    ids = {x["id"]: x["term_keys"] for x in body["review_findings"]}
    r05 = [x for x in body["review_findings"] if x["id"] == "NEGO-R05"]
    assert {k for x in r05 for k in x["term_keys"]} == {"pre_money_valuation", "equity_pct"} and "NEGO-R10" in ids
    for key in ("equity_pct", "pre_money_valuation"):
        t = Term.objects.get(deal=deal, key=key)
        term_service.remove(deal, key=key, base_version=t.version, actor=f)
    assert DealSummary.objects.get(deal=deal, version=1).status == "superseded"
    with django_capture_on_commit_callbacks(execute=True):
        body = api(f).post(f"{API}{deal.pk}/summary").json()
    assert "NEGO-R05" not in [x["id"] for x in body["review_findings"]]
    s = DealSummary(
        deal_id=deal.pk,
        version=9,
        terms=dict(REQUIRED),
        conflicts=[{"term_key": "equity_pct", "confirmed_value": "10.00", "extracted_value": "12.00"}],
        term_sources={"vesting": "ai_extracted"},
        unconfirmed_terms=[{"key": "board_seat", "state": "pending"}],
        source_hash="x",
        created_by_party="founder",
    )
    out = [x["id"] for x in review.deterministic(s)]
    assert {"NEGO-R08:equity_pct", "NEGO-R09", "NEGO-R10"} <= set(out)
