# mypy: ignore-errors
# ruff: noqa: S101
"""Memory, follow-up, isolation and budget (MENT-T69..T74, T82..T84, T86..T90)."""

from datetime import timedelta

import pytest
import time_machine
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.mentor import memory
from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread
from crowdraise.platform import ai_budget, rt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError

from .helpers import (
    API,
    MEMORY,
    STEPS,
    api,
    ask,
    ask_sse,
    assert_no_text_leak,
    code,
    items_url,
    make_item,
    make_startup,
    nothing_stored,
    post,
    reply,
    summary,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def budget_level(monkeypatch):
    def use(level):
        until = None if level == "normal" else ai_budget._next_month_start(timezone.now())
        monkeypatch.setattr(ai_budget, "policy", lambda: ai_budget.BudgetPolicy(level, until))

    return use


def thread_of(owner, startup):
    return MentorThread.objects.get_or_create(founder=owner, startup=startup)[0]


def fill(thread, count):
    start = timezone.now() - timedelta(hours=2)
    return [
        MentorMessage.objects.create(
            thread=thread, role="user", content=f"m{n}", created_at=start + timedelta(seconds=n)
        )
        for n in range(count)
    ]


def test_ment_t69_context(owner, startup):
    thread, now = thread_of(owner, startup), timezone.now()
    assert memory.build_context(thread, now) == memory.MentorContext("", [], [], [], 0, {})
    for n in range(25):
        make_item(owner, startup, f"open {n}", created_at=now - timedelta(hours=30 - n))
    for n in range(8):
        make_item(owner, startup, f"done {n}", status="done", completed_at=now - timedelta(hours=n))
    with CaptureQueriesContext(connection) as queries:
        context = memory.build_context(thread, now)
    assert len(queries) <= 3 and context.open_total == 25
    assert [(i["ref"], i["text"]) for i in context.open_items] == [(f"I{n + 1}", f"open {n}") for n in range(20)]
    assert [(i["ref"], i["text"]) for i in context.completed_items] == [(f"C{n + 1}", f"done {n}") for n in range(5)]
    assert set(context.ref_map) == {f"I{n}" for n in range(1, 21)}


def test_ment_t70_payload(ai, owner, client, startup):
    thread = thread_of(owner, startup)
    MentorThread.objects.filter(pk=thread.pk).update(summary_memory="Earlier advice")
    now = timezone.now()
    item = make_item(owner, startup, "Old step", created_at=now - timedelta(days=9))
    make_item(owner, startup, "Finished step", status="done", completed_at=now)
    ask(client, startup)
    payload = ai.payloads()[0]
    assert payload["summary_memory"] == "Earlier advice" and payload["open_total"] == 1
    assert payload["open_items"] == [{"ref": "I1", "text": "Old step", "measurable_outcome": "1 done", "age_days": 9}]
    assert payload["completed_items"][0]["text"] == "Finished step" and payload["followup_refs"] == ["I1"]
    assert str(item.pk) not in str(payload)


@pytest.mark.parametrize(
    ("age", "over", "expected"),
    [
        (timedelta(days=6, hours=23), {}, False),
        (timedelta(days=7), {}, True),
        (timedelta(days=8), {}, True),
        (timedelta(days=8), {"status": "done"}, False),
        (timedelta(days=8), {"status": "dismissed"}, False),
        (timedelta(days=8), {"asked": 23}, False),
        (timedelta(days=8), {"asked": 24}, True),
    ],
)
def test_ment_t71_eligibility(owner, startup, settings, age, over, expected):
    now = timezone.now()
    asked = over.pop("asked", None) if "asked" in over else None
    last = now - timedelta(hours=asked) if asked else None
    make_item(owner, startup, created_at=now - age, last_followup_at=last, **over)
    thread = thread_of(owner, startup)
    assert bool(memory.build_context(thread, now).followup_refs) is expected
    if asked:
        settings.MENTOR_FOLLOWUP_COOLDOWN_HOURS = 0
        assert memory.build_context(thread, now).followup_refs == ["I1"]


def test_ment_t71_three_oldest(owner, startup):
    now = timezone.now()
    ids = [make_item(owner, startup, created_at=now - timedelta(days=20 - n)).pk for n in range(5)]
    context = memory.build_context(thread_of(owner, startup), now)
    assert context.followup_refs == ["I1", "I2", "I3"] and context.followup_ids == ids[:3]


def test_ment_t72_t73_follow_up(ai, owner, client, startup):
    now = timezone.now()
    old = [make_item(owner, startup, f"old {n}", created_at=now - timedelta(days=30 - n)) for n in range(4)]
    ai.answers = [ProviderError("down")]
    assert post(client, startup).status_code == 503
    assert not MentorActionItem.objects.filter(last_followup_at__isnull=False).exists()

    ai.answers = [reply(follow_up="How is it going?")]
    _, events = ask_sse(client, startup)
    message = events[-1][1]["message"]
    assert message["content"] == "How is it going?\n\nAsk about what people did last time."
    assert "".join(data["text"] for name, data in events if name == "token") == message["content"]
    asked = MentorActionItem.objects.filter(last_followup_at__isnull=False)
    assert {item.pk for item in asked} == {item.pk for item in old[:3]}
    assert {item.last_followup_at for item in asked} == {MentorMessage.objects.get(role="user").created_at}


def test_ment_t74_nothing_due(ai, owner, client, startup):
    make_item(owner, startup)
    assert ask(client, startup)["message"]["content"] == "FAKE answer"
    assert ai.payloads()[0]["followup_refs"] == []
    ai.answers = [reply(follow_up="Unasked question?")]
    assert ask(client, startup)["message"]["content"].startswith("Unasked question?\n\n")
    assert not MentorActionItem.objects.filter(last_followup_at__isnull=False).exists()


def test_ment_t82_summary_after_an_answer(ai, worker, owner, client, startup):
    ai.answers, ai.summaries = [reply(STEPS[:2])], [summary("The founder is testing demand.")]
    last = ask(client, startup)["message"]
    worker.run()
    thread = thread_of(owner, startup)
    assert thread.summary_memory == "The founder is testing demand." and not thread.summary_stale
    assert str(thread.summarized_until_id) == last["id"]
    (payload,) = ai.payloads(MEMORY)
    assert [m["role"] for m in payload["messages"]] == ["user", "assistant"]
    assert payload["messages"][1]["steps"] == [s["text"] for s in STEPS[:2]] and payload["previous_summary"] == ""
    assert memory.update_summary(thread.pk) is False and len(ai.payloads(MEMORY)) == 1


def test_ment_t82_batches_of_twenty(ai, worker, owner, startup):
    thread = thread_of(owner, startup)
    messages = fill(thread, 45)
    ai.summaries = [summary(f"summary {n}") for n in range(3)]
    from crowdraise.mentor.tasks import update_memory

    update_memory.delay(str(thread.pk))
    worker.run()
    sent = [[m["content"] for m in p["messages"]] for p in ai.payloads(MEMORY)]
    assert [len(batch) for batch in sent] == [20, 20, 5] and sum(sent, []) == [f"m{n}" for n in range(45)]
    assert [p["previous_summary"] for p in ai.payloads(MEMORY)] == ["", "summary 0", "summary 1"]
    thread.refresh_from_db()
    assert thread.summary_memory == "summary 2" and thread.summarized_until == messages[-1]


@pytest.mark.parametrize(
    "failure",
    [
        ProviderError("down"),
        DomainError("ai_invalid_output", "x", 502),
        summary("x" * 4001),
        summary("  "),
        "degrade_1",
    ],
)
def test_ment_t82_t83_failure_keeps_the_old_summary(ai, worker, owner, client, startup, budget_level, failure):
    ai.summaries = [summary("Good summary")]
    ask(client, startup)
    worker.run()
    pointer = thread_of(owner, startup).summarized_until_id
    if failure == "degrade_1":
        budget_level("degrade_1")
    else:
        ai.summaries = [failure]
    ask(client, startup, "Second")  # the answer itself still works
    worker.run()
    thread = thread_of(owner, startup)
    assert (thread.summary_memory, thread.summary_stale) == ("Good summary", True)
    assert thread.summarized_until_id == pointer

    budget_level("normal")
    ai.summaries = [summary("Caught up")]
    ask(client, startup, "Third")
    worker.run()
    thread = thread_of(owner, startup)
    assert (thread.summary_memory, thread.summary_stale) == ("Caught up", False)
    assert [m["content"] for m in ai.payloads(MEMORY)[-1]["messages"]][::2] == ["Second", "Third"]


def test_ment_t84_next_answer_carries_the_summary(ai, worker, client, startup):
    ai.summaries = [summary("y" * 4000)]
    ask(client, startup)
    worker.run()
    ask(client, startup)
    assert ai.payloads()[-1]["summary_memory"] == "y" * 4000


def test_ment_t86_one_summary_at_a_time(ai, owner, startup):
    thread = thread_of(owner, startup)
    fill(thread, 2)
    lock = rt._redis().lock(f"mentor:summary:{thread.pk}", timeout=30)
    assert lock.acquire(blocking=False)
    try:
        assert memory.update_summary(thread.pk) is False and not ai.payloads(MEMORY)
    finally:
        lock.release()
    memory.update_summary(thread.pk)
    assert len(ai.payloads(MEMORY)) == 1


def test_ment_t87_privacy_sweep(ai, worker, owner, client, startup, json_logs):
    make_item(owner, startup, "Quokka old", created_at=timezone.now() - timedelta(days=9))
    ai.answers = [
        reply([{"text": "Quokka step", "measurable_outcome": "Quokka 1"}], answer="Quokka a", follow_up="Quokka f")
    ]
    ai.summaries = [summary("Quokka summary")]
    message = ask(client, startup, "Quokka question")["message"]
    client.patch(items_url(startup, message["steps"][0]["item_id"]), {"status": "done"}, format="json")
    worker.run()
    ai.summaries = [summary("Quokka " * 2000)]
    ask(client, startup, "Quokka again")
    worker.run()
    assert thread_of(owner, startup).summary_stale
    assert_no_text_leak(json_logs, "Quokka")


def test_ment_t88_admins_see_nothing(owner, startup, admin, admin_other):
    item = make_item(owner, startup)
    base = f"{API}/mentor/{startup.pk}"
    for user in (admin, admin_other, AdminFactory(super=True)):
        client = api(user)
        for response in (
            client.post(f"{base}/messages", {"content": "x"}, format="json"),
            client.get(f"{base}/history"),
            client.get(f"{base}/action-items"),
            client.patch(items_url(startup, item), {"status": "done"}, format="json"),
        ):
            assert response.status_code == 403 and code(response) == "forbidden_role"
    paths = api().get(f"{API}/schema?format=json").json()["paths"]
    assert not [path for path in paths if "/admin/" in path and "mentor" in path]


def test_ment_t89_two_startups(ai, worker, owner, client):
    a, b = make_startup(owner), make_startup(owner)
    ai.answers = [reply([{"text": "Only for B", "measurable_outcome": "1"}], answer="B answer")]
    ai.summaries = [summary("B summary")]
    ask(client, b, "B question")
    worker.run()
    ask(client, a, "A question")
    payload = ai.payloads()[-1]
    assert payload["startup_id"] == str(a.pk) and payload["history"] == [] and payload["open_items"] == []
    assert payload["summary_memory"] == "" and "B " not in str(payload) and "Only for" not in str(payload)
    assert len(client.get(f"{API}/mentor/{a.pk}/history").json()["results"]) == 2
    assert [i["text"] for i in client.get(items_url(b)).json()["results"]] == ["Only for B"]


def test_ment_t90_budget_levels(ai, client, startup, budget_level):
    budget_level("essential_only")
    response = post(client, startup)
    assert response.status_code == 503 and code(response) == "ai_paused" and nothing_stored(startup)
    budget_level("degrade_1")
    ask(client, startup)
    assert "model_override" not in ai.payloads()[-1]
    budget_level("degrade_2")
    ask(client, startup)
    assert ai.payloads()[-1]["model_override"] == "claude-haiku-5-5"


def test_ment_f04_message_times_never_go_back(client, startup):
    now = timezone.now()
    with time_machine.travel(now, tick=False):
        ask(client, startup, "one")
    with time_machine.travel(now - timedelta(seconds=5), tick=False):
        ask(client, startup, "two")
    rows = list(MentorMessage.objects.order_by("created_at"))
    assert [m.content for m in rows if m.role == "user"] == ["one", "two"]
    assert len({m.created_at for m in rows}) == 4
