# mypy: ignore-errors
# ruff: noqa: S101
"""Private risk reports and questions (LEGAL-T01 to T13)."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
import time_machine

from crowdraise.audit.models import AuditLog
from crowdraise.deals.models import DealStatus, DealSummary, PrivatePosition, Term
from crowdraise.events.models import OutboxEvent
from crowdraise.jobs.models import Job
from crowdraise.legal.ai_text import shorten
from crowdraise.legal.models import LegalQA, LegalRiskReport
from crowdraise.legal.tests.helpers import API, RISKS, api, assert_error, assert_labelled, blocks, open_deal

pytestmark = pytest.mark.django_db


def url(deal: Any, tail: str = "") -> str:
    return f"{API}/deals/{deal.pk}/legal/risk{tail}"


def analyse(user: Any, deal: Any, worker: Any) -> dict[str, Any]:
    response = api(user).post(url(deal))
    assert response.status_code == 202, response.content
    worker.run()
    return response.json()


def ask(user: Any, deal: Any, question: str = "What is a liquidation preference?") -> Any:
    return api(user).post(url(deal, "/questions"), {"question": question}, format="json")


def bad(text: str) -> dict[str, Any]:
    return {"summary": text, "risks": RISKS["risks"]}


def test_legal_t01_report(ai, worker, deal, investor) -> None:
    ai.on("legal_risk", RISKS)
    started = analyse(investor, deal, worker)
    assert Job.objects.get(pk=started["job_id"]).status == "succeeded" and started["status"] == "queued"
    body = api(investor).get(url(deal)).json()
    assert_labelled(body)
    assert body["party"] == "investor" and body["source"] == "current_terms" and body["qa"] == []
    assert (body["jurisdiction"], body["jurisdiction_label"]) == ("US-DE", "US federal + Delaware")
    (found,) = body["risks"]
    assert found.pop("id") and found == RISKS["risks"][0]
    assert body["ai_model"] == "fake-model" and body["ai_prompt_version"] == "legal_risk@v1"


def test_legal_t01_confirmed_summary_wins_over_panel_terms(ai, worker, deal, investor) -> None:
    ai.on("legal_risk", RISKS)
    DealSummary.objects.create(
        deal=deal,
        version=1,
        status=DealSummary.Status.CONFIRMED,
        terms={"instrument": "safe"},
        fee_rates={},
        source_hash="h",
        created_by_party="founder",
    )
    analyse(investor, deal, worker)
    assert LegalRiskReport.objects.get().source == "confirmed_summary"
    assert json.loads(blocks(ai.prompts("legal_risk")[0])["deal_terms"]) == {"instrument": "safe"}


def test_legal_t02_own_party_only(ai, worker, deal, investor, founder, outsider, contracts_admin) -> None:
    ai.on("legal_risk", RISKS)
    analyse(investor, deal, worker)
    assert_error(api(founder).get(url(deal)), 404, "no_risk_report")
    for user in (outsider, contracts_admin):
        assert_error(api(user).get(url(deal)), 404, "not_found")
        assert_error(api(user).post(url(deal)), 404, "not_found")
        assert_error(ask(user, deal), 404, "not_found")


def test_legal_t03_prompt_isolation(ai, worker, deal, investor, founder) -> None:
    PrivatePosition.objects.create(
        deal=deal, party="founder", term_key="equity_pct", direction="max", limit_value="77.77"
    )
    PrivatePosition.objects.create(
        deal=deal, party="investor", term_key="equity_pct", direction="min", limit_value="66.66"
    )
    ai.on("legal_risk", bad("FOUNDER-REPORT"), bad("INVESTOR-REPORT")).on("legal_qa", "FOUNDER-ANSWER", "An answer.")
    analyse(founder, deal, worker)
    assert ask(founder, deal, "FOUNDER-QUESTION").status_code == 200
    analyse(investor, deal, worker)
    assert ask(investor, deal).status_code == 200
    everything = json.dumps(ai.requests)
    assert "77.77" not in everything and "66.66" not in everything
    of_investor = [request for request in ai.requests if request["input"]["party"] == "investor"]
    assert len(of_investor) == 2 and "FOUNDER" not in json.dumps(of_investor)
    assert "INVESTOR-REPORT" in blocks(of_investor[1])["own_report"]


def test_legal_t04_one_running_job(ai, worker, deal, investor, founder) -> None:
    ai.on("legal_risk", RISKS)
    first, second = (api(investor).post(url(deal)).json()["job_id"] for _ in range(2))
    assert first == second and Job.objects.count() == 1
    assert api(founder).post(url(deal)).json()["job_id"] != first  # the other party has a job of their own
    worker.run()
    assert api(investor).post(url(deal)).json()["job_id"] != first


def test_legal_t05_refresh_adds_a_report(ai, worker, deal, investor) -> None:
    ai.on("legal_risk", bad("First."), bad("Second."))
    analyse(investor, deal, worker)
    Term.objects.filter(deal=deal, key="equity_pct").update(value="20.00")
    analyse(investor, deal, worker)
    assert api(investor).get(url(deal)).json()["summary"] == "Second."
    hashes = set(LegalRiskReport.objects.values_list("terms_hash", flat=True))
    assert LegalRiskReport.objects.count() == 2 and len(hashes) == 2


def test_legal_t06_forbidden_wording(ai, worker, deal, investor) -> None:
    ai.on("legal_risk", bad("You should  INVEST now."), RISKS)
    analyse(investor, deal, worker)
    first, second = ai.prompts("legal_risk")
    assert "corrections" not in blocks(first) and "you should invest" in blocks(second)["corrections"]
    assert LegalRiskReport.objects.count() == 1

    ai.on("legal_risk", bad("Don\u2019t invest."))
    job_id = analyse(investor, deal, worker)["job_id"]
    assert Job.objects.get(pk=job_id).error["code"] == "ai_invalid_output"
    assert len(ai.prompts("legal_risk")) == 4 and LegalRiskReport.objects.count() == 1


@pytest.mark.parametrize("change", [{"term_key": "made_up"}, {"term_key": None, "clause_ref": None}])
def test_legal_t07_every_risk_names_a_real_term(ai, worker, deal, investor, change) -> None:
    ai.on("legal_risk", {**RISKS, "risks": [{**RISKS["risks"][0], **change}]})
    job_id = analyse(investor, deal, worker)["job_id"]
    assert Job.objects.get(pk=job_id).error["code"] == "ai_invalid_output"
    assert len(ai.prompts("legal_risk")) == 2 and not LegalRiskReport.objects.exists()


def test_legal_t08_question(ai, worker, deal, investor) -> None:
    ai.on("legal_qa", "It decides who is paid first.")
    body = ask(investor, deal, "  What is a liquidation preference? ").json()
    assert_labelled(body)
    assert body["question"] == "What is a liquidation preference?" and body["answer"] == "It decides who is paid first."
    assert LegalQA.objects.get().report is None  # works before any report
    ai.on("legal_risk", RISKS)
    analyse(investor, deal, worker)
    assert ask(investor, deal, "And then?").status_code == 200
    assert "What is a liquidation preference?" in blocks(ai.prompts("legal_qa")[-1])["own_previous_qa"]
    assert [row["question"] for row in api(investor).get(url(deal)).json()["qa"]] == [
        "And then?",
        "What is a liquidation preference?",
    ]


def test_legal_t08_forbidden_answer_and_long_answer(ai, deal, investor) -> None:
    ai.on("legal_qa", "You should sign.")
    assert_error(ask(investor, deal), 502, "ai_invalid_output")
    assert len(ai.prompts("legal_qa")) == 2 and not LegalQA.objects.exists()
    ai.on("legal_qa", "A sentence here. " * 200)
    answer = ask(investor, deal).json()["answer"]
    assert len(answer) <= 2000 and answer.endswith("here.")
    assert shorten("x" * 30, 10) == "x" * 10


@pytest.mark.parametrize("question", ["", "   ", "x" * 1001, None])
def test_legal_t09_question_length(ai, deal, investor, question) -> None:
    assert assert_error(ask(investor, deal, question), 400, "validation_error")["fields"]["question"]
    assert ai.requests == []


def test_legal_t10_daily_limit(ai, deal, investor, founder) -> None:
    ai.on("legal_qa", "An answer.")
    other = open_deal(founder, investor)
    with time_machine.travel(datetime(2026, 12, 29, 22, 0, tzinfo=UTC), tick=False) as clock:
        for number in range(20):
            row = LegalQA.objects.create(
                deal=deal if number % 2 else other, party="investor", user=investor, question="q", answer="a"
            )
        assert row.created_at.day == 29
        response = ask(investor, deal)
        details = assert_error(response, 429, "rate_limited")
        assert details["limit"] == 20 and details["reset_at"] == "2026-12-30T00:00:00Z"
        assert response.headers["Retry-After"] == "7200" and ai.requests == []
        assert ask(founder, deal).status_code == 200  # the limit is per user
        clock.move_to(datetime(2026, 12, 30, 0, 1, tzinfo=UTC))
        assert ask(investor, deal).status_code == 200


def test_legal_t11_abandoned_deal(ai, worker, deal, investor) -> None:
    ai.on("legal_risk", RISKS)
    analyse(investor, deal, worker)
    deal.status = DealStatus.ABANDONED
    deal.save(update_fields=["status"])
    assert_error(api(investor).post(url(deal)), 409, "deal_closed")
    assert_error(ask(investor, deal), 409, "deal_closed")
    assert api(investor).get(url(deal)).status_code == 200


def test_legal_t12_private_message(ai, worker, deal, investor, published) -> None:
    ai.on("legal_risk", RISKS)
    analyse(investor, deal, worker)
    report = LegalRiskReport.objects.get()
    assert [message for message in published if message[1].startswith("legal.")] == [
        (f"room:{deal.pk}:party:investor", "legal.risk_ready", {"report_id": str(report.pk)})
    ]


def test_legal_t13_nothing_private_in_audit_outbox_or_logs(ai, worker, deal, investor, capfd, caplog) -> None:
    ai.on("legal_risk", bad("SECRET-SUMMARY")).on("legal_qa", "SECRET-ANSWER")
    analyse(investor, deal, worker)
    assert ask(investor, deal, "SECRET-QUESTION").status_code == 200
    entry = AuditLog.objects.get(action="legal.risk_analysed")
    assert entry.target_id == str(deal.pk)
    rows = [*AuditLog.objects.values(), *OutboxEvent.objects.values(), *Job.objects.values()]
    printed = capfd.readouterr()
    assert "SECRET" not in str(rows) + printed.out + printed.err + caplog.text


def test_legal_t97_errors_are_documented(client: Any) -> None:
    paths = client.get(f"{API}/schema", HTTP_ACCEPT="application/vnd.oai.openapi+json").json()["paths"]

    def statuses(path: str, method: str) -> set[str]:
        return set(paths[f"{API}{path}"][method]["responses"])

    assert {"202", "404", "409"} <= statuses("/deals/{deal_id}/legal/risk", "post")
    assert {"200", "404"} <= statuses("/deals/{deal_id}/legal/risk", "get")
    questions = statuses("/deals/{deal_id}/legal/risk/questions", "post")
    assert {"200", "400", "404", "409", "429", "502", "503"} <= questions
    for path in ("briefing", "record"):
        assert {"200", "404"} <= statuses(f"/contracts/{{contract_id}}/{path}", "get")
