# mypy: ignore-errors
# ruff: noqa: S101
"""De-duplication of new steps against open items (MENT-T75..T81)."""

from datetime import timedelta

import pytest
from django.utils import timezone
from hypothesis import given
from hypothesis import strategies as st

from crowdraise.mentor.items import normalize, similarity
from crowdraise.mentor.models import MentorActionItem

from .helpers import STEP, STEPS, ask, make_item, reply

BASE = "Interview 10 customers this week and log their top 3 pains."


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (BASE, "Interview 10 customers this week and write down their top 3 pains.", 0.911),
        (BASE, "Interview ten customers this week and log their top three pains.", 0.909),
        ("Book 5 customer interviews this week", "Book five customer interviews this week", 0.933),
        (BASE, "INTERVIEW 10 customers, this week - and log their top 3 pains!", 1.0),
        (
            "Set up a weekly metrics dashboard tracking MRR and churn",
            "Create a weekly dashboard for MRR and churn",
            0.747,
        ),
        ("Interview 10 customers this week.", "Draft a hiring plan for two engineers.", 0.261),
    ],
)
def test_ment_t75_similarity(a, b, expected):
    assert similarity(a, b) == pytest.approx(expected, abs=0.0006)
    assert similarity(a, b) == similarity(b, a)


@given(st.text(max_size=200), st.text(max_size=200))
def test_ment_t75_similarity_properties(a, b):
    assert similarity(a, b) == similarity(b, a)
    assert similarity(a, a) == 1 and 0 <= similarity(a, b) <= 1
    assert normalize(normalize(a)) == normalize(a)


def step(text, ref=None):
    return {"text": text, "measurable_outcome": "1 done", "ref": ref}


def ask_with(ai, client, startup, *steps):
    ai.answers = [reply(list(steps))]
    return ask(client, startup)["message"]["steps"]


@pytest.mark.django_db
def test_ment_t76_refs(ai, owner, client, startup):
    now = timezone.now()
    first = make_item(owner, startup, STEPS[0]["text"], created_at=now - timedelta(days=2))
    second = make_item(owner, startup, STEPS[1]["text"], created_at=now - timedelta(days=1))
    done = make_item(owner, startup, STEPS[2]["text"], status="done", completed_at=now)
    linked, unknown, finished = ask_with(
        ai, client, startup, step("Completely new wording", "I2"), step("Unrelated zebra", "I9"), step("Quiz", "C1")
    )
    assert linked["item_id"] == str(second.pk) and linked["linked_existing"]
    assert linked["text"] == "Completely new wording"  # the message keeps what was said
    assert not unknown["linked_existing"] and not finished["linked_existing"]
    assert finished["item_id"] != str(done.pk) and first.status == "open"
    assert MentorActionItem.objects.count() == 5


@pytest.mark.django_db
def test_ment_t77_items_beyond_the_prompt_are_compared(ai, owner, client, startup):
    now = timezone.now()
    subjects = ["pricing", "hiring", "legal", "metrics", "press"]
    items = [
        make_item(
            owner, startup, f"{subjects[n % 5]} {chr(97 + n) * 12} task", created_at=now - timedelta(hours=60 - n)
        )
        for n in range(25)
    ]
    (found,) = ask_with(ai, client, startup, step(items[24].text + "!"))
    assert str(items[24].pk) not in str(ai.payloads()[-1])
    assert len(ai.payloads()[-1]["open_items"]) == 20 and items[24].text not in str(ai.payloads()[-1])
    assert found["item_id"] == str(items[24].pk) and found["linked_existing"]
    assert MentorActionItem.objects.count() == 25


@pytest.mark.django_db
@pytest.mark.parametrize("status", ["done", "dismissed"])
def test_ment_t78_closed_items_are_not_linked(ai, owner, client, startup, status):
    old = make_item(owner, startup, STEP["text"], status=status)
    (found,) = ask_with(ai, client, startup, STEP)
    assert not found["linked_existing"] and found["item_id"] != str(old.pk)


@pytest.mark.django_db
def test_ment_t79_item_ticked_while_answering(ai, owner, client, startup):
    item = make_item(owner, startup, STEP["text"])

    def tick(body):
        assert body["open_items"][0]["ref"] == "I1"
        MentorActionItem.objects.filter(pk=item.pk).update(status="done")
        return reply([step(STEP["text"], "I1")])

    ai.answers = [tick]
    (found,) = ask(client, startup)["message"]["steps"]
    assert not found["linked_existing"] and found["item_id"] != str(item.pk)


@pytest.mark.django_db
def test_ment_t80_twins_in_one_answer(ai, client, startup, json_logs):
    first, second = ask_with(ai, client, startup, step("Call five users today"), step("Call five users today!"))
    assert second["linked_existing"] and second["item_id"] == first["item_id"]
    assert MentorActionItem.objects.count() == 1
    (line,) = [entry for entry in json_logs if entry["event"] == "mentor.answered"]
    assert (line["linked_count"], line["created_count"]) == (1, 1)


@pytest.mark.django_db
def test_ment_t80_other_scripts(ai, client, startup):
    """Text without a-z letters or digits normalises to nothing; it must not all count as the same step."""
    steps = [step("عملاء سے بات کریں"), step("قیمت طے کریں"), step("عملاء  سے بات کریں")]
    a, b, c = ask_with(ai, client, startup, *steps)
    assert a["item_id"] == c["item_id"] != b["item_id"]


@pytest.mark.django_db
def test_ment_t81_same_question_twice(ai, client, startup):
    first = ask_with(ai, client, startup, *STEPS[:3])
    second = ask_with(ai, client, startup, *STEPS[:3])
    assert [s["item_id"] for s in first] == [s["item_id"] for s in second]
    assert all(s["linked_existing"] for s in second) and MentorActionItem.objects.count() == 3
    assert {i["text"] for i in ai.payloads()[-1]["open_items"]} == {s["text"] for s in STEPS[:3]}
