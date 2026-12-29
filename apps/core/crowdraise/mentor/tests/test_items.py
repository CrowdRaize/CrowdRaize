# mypy: ignore-errors
# ruff: noqa: S101
"""Steps and action items (MENT-T55..T68)."""

import json
import threading
import uuid
from datetime import timedelta
from itertools import product
from pathlib import Path

import jsonschema
import pytest
import time_machine
from django.conf import settings as django_settings
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from crowdraise.events.models import OutboxEvent
from crowdraise.mentor.models import MentorActionItem, MentorMessage

from .helpers import (
    STEP,
    STEPS,
    api,
    ask,
    ask_sse,
    assert_no_text_leak,
    code,
    fields,
    founder,
    items_url,
    make_item,
    make_startup,
    nothing_stored,
    post,
    reply,
)

pytestmark = pytest.mark.django_db
SCHEMAS = Path(django_settings.BASE_DIR).parents[1] / "packages" / "schemas" / "ai"
STEP_SCHEMAS = ("mentor_answer.v1", "mentor_answer.v2", "mentor_answer_followup.v2")


def load(name):
    return json.loads((SCHEMAS / f"{name}.json").read_text(encoding="utf-8"))


def patch(client, startup, item, body):
    return client.patch(items_url(startup, item), body, format="json")


@pytest.mark.parametrize("name", ["mentor_reply.v1", *STEP_SCHEMAS, "mentor_memory.v1"])
def test_ment_t55_schemas(name):
    schema = load(name)
    jsonschema.Draft202012Validator.check_schema(schema)
    check = jsonschema.Draft202012Validator(schema)
    example = schema["examples"][0]
    assert check.is_valid(example) and not check.is_valid({**example, "extra": 1}) and not check.is_valid({})
    if name not in STEP_SCHEMAS:
        return
    step = example["steps"][0]
    assert check.is_valid({**example, "steps": [step] * 5})
    bad = [
        [],
        [step] * 6,
        [{**step, "text": "x" * 201}],
        [{k: v for k, v in step.items() if k != "measurable_outcome"}],
        [{**step, "extra": 1}],
        [{**step, "references_item": "C1"}],
    ]
    assert not any(check.is_valid({**example, "steps": steps}) for steps in bad)
    if name != "mentor_answer.v1":
        assert check.is_valid({**example, "steps": [{**step, "references_item": "I2"}]})
        assert check.is_valid({**example, "follow_up": None}) is (name == "mentor_answer.v2")


def test_ment_t56_never_more_than_five_steps(ai, client, startup):
    ai.answers = [reply([*STEPS, {**STEP, "text": "One too many"}]), reply(STEPS)]
    response = post(client, startup)
    assert response.status_code == 502 and code(response) == "ai_invalid_output" and nothing_stored(startup)
    assert len(ask(client, startup)["message"]["steps"]) == 5
    assert MentorActionItem.objects.count() == 5


def test_ment_t57_steps_become_items(ai, owner, client, startup):
    ai.answers = [reply(STEPS[:3])]
    message = ask(client, startup)["message"]
    assert [set(s) for s in message["steps"]] == [{"text", "measurable_outcome", "item_id", "linked_existing"}] * 3
    for step in message["steps"]:
        item = MentorActionItem.objects.get(pk=step["item_id"])
        assert step["linked_existing"] is False
        assert (item.text, item.measurable_outcome) == (step["text"], step["measurable_outcome"])
        assert (item.founder, item.startup, str(item.source_message_id)) == (owner, startup, message["id"])
        assert item.status == "open"


def test_ment_t58_whitespace(ai, client, startup):
    ai.answers = [reply([{"text": "  Call\n five\t users ", "measurable_outcome": " 5  calls "}])]
    step = ask(client, startup)["message"]["steps"][0]
    assert (step["text"], step["measurable_outcome"]) == ("Call five users", "5 calls")
    for empty in ({**STEP, "text": " \n "}, {**STEP, "measurable_outcome": " "}):
        before = MentorMessage.objects.count()
        ai.answers = [reply([STEP, empty])]
        assert code(post(client, startup)) == "ai_invalid_output"
        assert MentorMessage.objects.count() == before


def test_ment_t59_unmeasurable_outcome(ai, client, startup, json_logs):
    ai.answers = [reply([{"text": "Quokka step", "measurable_outcome": "Quokka feels better"}])]
    message = ask(client, startup)["message"]
    (line,) = [entry for entry in json_logs if entry["event"] == "mentor.step_unmeasurable"]
    assert line["message_id"] == message["id"] and len(message["steps"]) == 1
    assert_no_text_leak(json_logs, "Quokka")


def test_ment_t60_list(owner, client, startup):
    now = timezone.now()
    with time_machine.travel(now, tick=False):
        for n in range(23):
            make_item(owner, startup, f"open {n}", created_at=now - timedelta(days=30 - n, hours=1))
        done = make_item(owner, startup, "done", status="done", completed_at=now)
        make_item(owner, startup, "dismissed", status="dismissed")
        with CaptureQueriesContext(connection) as queries:
            first = client.get(items_url(startup)).json()
        assert len([q for q in queries.captured_queries if "mentor_" in q["sql"]]) == 1
        second = client.get(items_url(startup), {"cursor": first["next_cursor"]}).json()
        rows = first["results"] + second["results"]
        assert [r["text"] for r in rows] == [f"open {n}" for n in reversed(range(23))]
        assert [r["age_days"] for r in rows] == list(range(8, 31))
        assert set(rows[0]) == {
            "id",
            "text",
            "measurable_outcome",
            "status",
            "source_message",
            "completed_at",
            "created_at",
            "status_changed_at",
            "age_days",
        }
        (row,) = client.get(items_url(startup), {"status": "done"}).json()["results"]
        assert row["id"] == str(done.pk) and row["age_days"] is None and row["completed_at"]
        assert len(client.get(items_url(startup), {"status": "dismissed"}).json()["results"]) == 1
        assert len(client.get(items_url(startup), {"status": "all", "limit": 100}).json()["results"]) == 25
    assert list(fields(client.get(items_url(startup), {"status": "nope"}))) == ["status"]


@pytest.mark.parametrize(("before", "after"), list(product(["open", "done", "dismissed"], repeat=2)))
def test_ment_t61_t65_transitions(owner, client, startup, before, after):
    past = timezone.now() - timedelta(days=1)
    item = make_item(owner, startup, status=before, completed_at=past if before == "done" else None)
    response = patch(client, startup, item, {"status": after})
    item.refresh_from_db()
    events = OutboxEvent.objects.filter(type="mentor.item_status_changed")
    if before == after:
        assert response.status_code == 200 and item.status_changed_at is None and not events.exists()
        assert item.completed_at == (past if before == "done" else None)
    elif "open" in (before, after):
        assert response.status_code == 200 and response.json()["status"] == item.status == after
        assert (item.completed_at is not None) is (after == "done") and item.status_changed_at is not None
        assert events.get().payload == {
            "item_id": str(item.pk),
            "startup_id": str(startup.pk),
            "from_status": before,
            "to_status": after,
        }
    else:
        assert response.status_code == 409 and code(response) == "illegal_transition"
        assert response.json()["error"]["details"] == {"from": before, "to": after, "allowed": ["open"]}
        assert item.status == before and not events.exists()


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"status": "done", "text": "x"}, "text"),
        ({"status": "nope"}, "status"),
        ({"text": "x"}, "text"),
        ({}, "status"),
    ],
)
def test_ment_t62_patch_validation(owner, client, startup, body, field):
    item = make_item(owner, startup)
    assert field in fields(patch(client, startup, item, body))
    item.refresh_from_db()
    assert item.status == "open"


def test_ment_t63_only_your_own_items(owner, client, startup, other_founder, investor, admin):
    theirs = make_startup(other_founder)
    second = make_startup(owner)
    item = make_item(owner, startup)
    for target, item_id in (
        (theirs, make_item(other_founder, theirs)),
        (startup, make_item(other_founder, theirs)),
        (second, item),
        (startup, uuid.uuid4()),
    ):
        response = patch(client, target, item_id, {"status": "done"})
        assert response.status_code == 404 and code(response) == "not_found"
    for user in (investor, admin):
        for response in (patch(api(user), startup, item, {"status": "done"}), api(user).get(items_url(startup))):
            assert response.status_code == 403 and code(response) == "forbidden_role"
    assert not MentorActionItem.objects.exclude(status="open").exists()


@pytest.mark.django_db(transaction=True)
def test_ment_t64_simultaneous_changes():
    owner = founder()
    startup = make_startup(owner)
    item = make_item(owner, startup)
    barrier, codes = threading.Barrier(2), []

    def change(status):
        try:
            client = api(owner)
            barrier.wait(20)
            codes.append(patch(client, startup, item, {"status": status}).status_code)
        finally:
            connection.close()

    threads = [threading.Thread(target=change, args=(status,)) for status in ("done", "dismissed")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    item.refresh_from_db()
    assert sorted(codes) == [200, 409] and item.status in ("done", "dismissed")
    assert (item.completed_at is not None) is (item.status == "done")


def test_ment_t66_other_methods(owner, client, startup):
    url = items_url(startup, make_item(owner, startup))
    responses = [client.put(url, {}, format="json"), client.delete(url), client.post(items_url(startup), {})]
    assert [r.status_code for r in responses] == [405] * 3


def test_ment_t67_item_ids_in_both_formats(ai, client, startup):
    ai.answers = [reply(STEPS[:2]), reply(STEPS[2:4])]
    ids = [s["item_id"] for s in ask(client, startup)["message"]["steps"]]
    _, events = ask_sse(client, startup)
    ids += [s["item_id"] for s in events[-1][1]["message"]["steps"]]
    assert ids == [str(MentorActionItem.objects.get(text=step["text"]).pk) for step in STEPS[:4]]


def test_ment_t68_item_queries(ai, client, startup):
    ai.answers = [reply(STEPS)]
    with CaptureQueriesContext(connection) as queries:
        ask(client, startup)
    writes = [q["sql"] for q in queries.captured_queries if '"mentor_mentoractionitem"' in q["sql"]]
    assert sum(sql.startswith("INSERT") for sql in writes) == 1
    # Two reads build the context before the answer; persisting adds one locked read and one bulk insert.
    assert len([sql for sql in writes if "FOR UPDATE" in sql]) == 1 and len(writes) == 4
