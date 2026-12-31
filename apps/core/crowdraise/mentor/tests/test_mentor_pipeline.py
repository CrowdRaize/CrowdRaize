# mypy: ignore-errors
# ruff: noqa: S101
"""Journeys across the MENT features (ment.module.prompt.md P01..P08). The AI service side of each rule is tested in
`apps/ai/tests/test_mentor_graph.py`; P09 is `test_ment_t43_openapi` and P10 is the whole suite."""

import io
from datetime import timedelta

import pytest
import time_machine
from django.core.management import call_command
from django.utils import timezone

from crowdraise.mentor import kb
from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread

from .helpers import (
    API,
    KB,
    MEMORY,
    STEP,
    STEPS,
    api,
    ask,
    assert_no_text_leak,
    items_url,
    kb_body,
    kb_file,
    make_item,
    make_startup,
    reply,
    summary,
    text,
)
from .test_memory import budget_level  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db


def cite_from_index(ai):
    """Answers like the graph: cites a document only while its text is in the knowledge base."""

    def answer(body):
        found = [key for (name, key), value in ai.chunks.items() if name == "kb_global" and body["question"] in value]
        cites = [{"type": "chunk", "ref": f"{key}#0", "title": "t", "snippet": "s"} for key in found]
        return reply(citations=cites, route="kb" if cites else "none")

    return answer


def test_ment_p01_document_life(ai, worker, admin, admin_client, client, startup):
    row = admin_client.post(KB, kb_body(kb_file(admin, text("Quokkas interview well"))), format="json").json()
    worker.run()
    ai.answers = [cite_from_index(ai)] * 2
    cited = ask(client, startup, "Quokkas interview well")["message"]
    assert cited["route"] == "kb" and cited["citations"][0]["ref"] == f"kb_doc:{row['id']}#0"
    assert admin_client.delete(f"{KB}/{row['id']}", {"reason": "Outdated"}, format="json").status_code == 204
    gone = ask(client, startup, "Quokkas interview well")["message"]
    assert gone["route"] == "none" and gone["citations"] == []


def test_ment_p02_p03_items_through_a_conversation(ai, worker, client, startup, monkeypatch):
    monkeypatch.setattr(kb.time, "sleep", lambda seconds: worker.run())
    call_command("seed_kb", stdout=io.StringIO())
    ai.answers = [reply([step]) for step in STEPS[:3]]
    steps = [ask(client, startup, f"question {n}")["message"]["steps"][0] for n in range(3)]
    for step, status in zip(steps, ("done", "dismissed"), strict=False):
        url = items_url(startup, step["item_id"])
        assert client.patch(url, {"status": status}, format="json").status_code == 200
    ai.answers = [reply([{**STEPS[2], "ref": "I1"}, STEPS[3]])]
    fourth = ask(client, startup, "question 3")["message"]["steps"]
    payload = ai.payloads()[-1]
    assert [i["text"] for i in payload["open_items"]] == [STEPS[2]["text"]]
    assert [i["text"] for i in payload["completed_items"]] == [STEPS[0]["text"]]
    assert fourth[0]["item_id"] == steps[2]["item_id"] and [s["linked_existing"] for s in fourth] == [True, False]
    rows = client.get(f"{API}/mentor/{startup.pk}/history").json()["results"]
    assert len(rows) == 8 and [r["content"] for r in rows if r["role"] == "user"] == [
        f"question {n}" for n in (3, 2, 1, 0)
    ]
    assert MentorActionItem.objects.count() == 4


def test_ment_p04_follow_up_clock(ai, owner, client, startup):
    now = timezone.now()
    item = make_item(owner, startup, STEP["text"], created_at=now - timedelta(days=8))
    due = []
    for hours in (0, 23, 25):
        with time_machine.travel(now + timedelta(hours=hours), tick=False):
            due.append(ask(client, startup)["message"]["content"].startswith("FAKE follow-up?\n\n"))
    assert due == [True, False, True]
    item.refresh_from_db()
    assert abs(item.last_followup_at - (now + timedelta(hours=25))) < timedelta(seconds=1)


def test_ment_p05_rolling_summary(ai, worker, owner, client, startup):
    for turn in range(5):
        ai.summaries = [summary(f"summary {turn}")]
        last = ask(client, startup, f"turn {turn}")["message"]
        worker.run()
        thread = MentorThread.objects.get()
        assert thread.summary_memory == f"summary {turn}" and str(thread.summarized_until_id) == last["id"]
    assert ai.payloads()[-1]["summary_memory"] == "summary 3"
    assert all(len(p["messages"]) == 2 for p in ai.payloads(MEMORY))


def test_ment_p06_two_founders(ai, worker, owner, client, startup, other_founder):
    theirs = make_startup(other_founder)
    other = api(other_founder)
    ai.answers = [reply([{"text": "Theirs", "measurable_outcome": "1"}], answer="Secret answer")]
    ai.summaries = [summary("Secret summary")]
    ask(other, theirs, "Secret question")
    worker.run()
    ask(client, startup)
    payload = str(ai.payloads()[-1])
    assert "Secret" not in payload and "Theirs" not in payload and str(theirs.pk) not in payload
    assert client.get(items_url(theirs)).status_code == 404
    assert "Secret" not in client.get(f"{API}/mentor/{startup.pk}/history").content.decode()


def test_ment_p07_budget_walk(ai, worker, client, startup, budget_level):  # noqa: F811 - the imported fixture
    summaries = lambda: len(ai.payloads(MEMORY))  # noqa: E731
    ask(client, startup, "normal")
    worker.run()
    assert summaries() == 1
    for level, override in (("degrade_1", None), ("degrade_2", "claude-haiku-5-5")):
        budget_level(level)
        ask(client, startup, level)
        worker.run()
        assert ai.payloads()[-1].get("model_override") == override and summaries() == 1
    budget_level("essential_only")
    stored = MentorMessage.objects.count()
    response = client.post(f"{API}/mentor/{startup.pk}/messages", {"content": "x"}, format="json")
    assert response.status_code == 503 and MentorMessage.objects.count() == stored
    budget_level("normal")
    ask(client, startup, "back")
    worker.run()
    assert len(ai.payloads(MEMORY)[-1]["messages"]) == 6 and not MentorThread.objects.get().summary_stale


def test_ment_p08_labels_and_privacy(ai, worker, client, startup, json_logs):
    for n in range(3):
        ai.answers = [reply([{"text": f"Quokka {n}", "measurable_outcome": "1"}], answer="Quokka")]
        ai.summaries = [summary("Quokka")]
        ask(client, startup, "Quokka?")
        worker.run()
    rows = client.get(f"{API}/mentor/{startup.pk}/history").json()["results"]
    answers = [r for r in rows if r["role"] == "assistant"]
    assert len(answers) == 3
    assert all(r["ai_generated"] and r["advisory_scope"] == "information_only" for r in answers)
    assert_no_text_leak(json_logs, "Quokka")
