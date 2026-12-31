# mypy: ignore-errors
# ruff: noqa: S101
"""The mentor conversation (MENT-T29..T44)."""

import threading
import uuid
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from crowdraise.accounts.models import UserStatus
from crowdraise.events.models import OutboxEvent
from crowdraise.mentor import services
from crowdraise.mentor.models import MentorMessage, MentorThread
from crowdraise.platform import rt
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError

from .helpers import (
    API,
    QUESTION,
    STEPS,
    api,
    ask,
    ask_sse,
    assert_no_text_leak,
    code,
    fields,
    founder,
    make_startup,
    nothing_stored,
    post,
    reply,
)

pytestmark = pytest.mark.django_db


def history(client, startup, **params):
    return client.get(f"{API}/mentor/{getattr(startup, 'pk', startup)}/history", params)


def test_ment_t29_json_answer(ai, client, startup):
    ai.answers = [reply()]
    body = ask(client, startup)
    user, message = body["user_message"], body["message"]
    assert (user["role"], user["content"]) == ("user", QUESTION)
    assert message["route"] == "kb" and message["confidence"] == 0.813
    assert set(message["citations"][0]) == {"type", "ref", "title", "snippet"}
    assert message["ai_generated"] is True and message["ai_model"] == "claude-sonnet-5-5"
    assert message["ai_prompt_version"] == "mentor_answer@v3"
    assert message["advisory_scope"] == "information_only"
    stored = list(MentorMessage.objects.order_by("created_at"))
    assert [m.role for m in stored] == ["user", "assistant"]
    assert [str(m.pk) for m in stored] == [user["id"], message["id"]]


def test_ment_t30_streamed_answer(ai, client, startup):
    answer = "Ask about  what people did.\n\n- One\n- Two " + "supercalifragilistic " * 6 + "end"
    ai.answers = [reply(answer=answer)]
    response, events = ask_sse(client, startup)
    assert response["Content-Type"].startswith("text/event-stream")
    assert response["Cache-Control"] == "no-cache" and response["X-Accel-Buffering"] == "no"
    names = [name for name, _ in events]
    assert names == ["token"] * (len(names) - 2) + ["meta", "done"] and len(names) > 4
    tokens = [data["text"] for name, data in events if name == "token"]
    done = events[-1][1]
    assert "".join(tokens) == done["message"]["content"] == answer
    assert all(token[-1].isspace() and 40 <= len(token) < 62 for token in tokens[:-1])
    assert events[-2][1] == {
        key: done["message"][key] for key in ("route", "confidence", "citations", "advisory_scope", "ai_generated")
    }
    assert done["user_message"]["content"] == QUESTION


@pytest.mark.parametrize("content", ["", "  \n ", "x" * 2001, None, 7, ["x"], "\x00"])
def test_ment_t31_bad_content(ai, client, startup, content):
    assert list(fields(post(client, startup, content))) == ["content"]
    assert not ai.payloads() and nothing_stored(startup)


def test_ment_t31_longest_question(client, startup):
    assert post(client, startup, "x" * 2000).status_code == 201
    assert post(client, startup, "NUL\x00 is removed").json()["user_message"]["content"] == "NUL is removed"


def test_ment_t32_roles(startup, investor, engineer, admin):
    for user in (investor, engineer, admin):
        response = post(api(user), startup)
        assert response.status_code == 403 and code(response) == "forbidden_role"
    assert post(api(), startup).status_code == 401
    suspended = post(api(founder(status=UserStatus.SUSPENDED)), startup)
    assert suspended.status_code == 403 and code(suspended) == "account_not_active"


def test_ment_t33_other_startups_do_not_exist(client, other_founder):
    for target in (make_startup(other_founder), uuid.uuid4(), "not-a-uuid"):
        for response in (post(client, target), history(client, target)):
            assert response.status_code == 404 and code(response) == "not_found"


@pytest.mark.parametrize(
    ("error", "status", "expected"),
    [
        (ProviderError("down"), 503, "ai_unavailable"),
        (AiPaused(timezone.now(), "essential_only"), 503, "ai_paused"),
        (DomainError("ai_quota_exceeded", "x", 429), 429, "ai_quota_exceeded"),
        (DomainError("ai_invalid_output", "x", 502), 502, "ai_invalid_output"),
    ],
)
def test_ment_t34_failures_store_nothing(ai, client, startup, error, status, expected):
    for accept in ("application/json", "text/event-stream"):
        ai.answers = [error]
        response = post(client, startup, accept=accept)
        assert response.status_code == status and code(response) == expected
        assert response["Content-Type"].startswith("application/json")
        assert nothing_stored(startup)
    assert expected != "ai_paused" or response.json()["error"]["details"]["until"]
    assert post(client, startup).status_code == 201  # the lock was released


@pytest.mark.parametrize(
    "over",
    [
        {"answer": ""},
        {"answer": "x" * 3001},
        {"route": "other"},
        {"confidence": None},
        {"confidence": 1.2},
        {"steps": []},
        {"steps": "x"},
        {"steps": ["x"]},
        {"follow_up": "x" * 401},
    ],
)
def test_ment_t34_unusable_answers(ai, client, startup, over):
    ai.answers = [{**reply(), **over}]
    response = post(client, startup)
    assert response.status_code == 502 and code(response) == "ai_invalid_output" and nothing_stored(startup)


def test_ment_t35_one_thread_per_startup(owner, client, startup):
    ask(client, startup)
    ask(client, startup, "And then?")
    ask(client, make_startup(owner))
    assert MentorThread.objects.filter(founder=owner).count() == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        MentorThread.objects.create(founder=owner, startup=startup)


def test_ment_t36_lock(ai, client, startup):
    seen = []

    def slow(body):
        seen.append(post(client, startup))  # arrives while the first call is still being answered
        return reply()

    ai.answers = [slow]
    ask(client, startup)
    assert seen[0].status_code == 409 and code(seen[0]) == "turn_in_progress"
    assert MentorMessage.objects.count() == 2
    ask(client, startup)


def test_ment_t36_expired_lock_belongs_to_the_next_request(ai, client, startup):
    thread_key = []

    def expires(body):
        key = f"mentor:thread:{MentorThread.objects.get().pk}"
        thread_key.append(key)
        assert 0 < rt._redis().ttl(key) <= services.LOCK_SECONDS
        rt._redis().set(key, "another request", ex=60)
        return reply()

    ai.answers = [expires]
    ask(client, startup)
    try:
        assert rt._redis().get(thread_key[0]) == b"another request"  # not released by the first one
        assert post(client, startup).status_code == 409
    finally:
        rt._redis().delete(thread_key[0])
    ask(client, startup)


def test_ment_t37_history_pages(owner, client, startup, other_founder):
    empty = history(client, startup)
    assert empty.status_code == 200 and empty.json() == {"results": [], "next_cursor": None}
    assert not MentorThread.objects.exists()
    thread = MentorThread.objects.create(founder=owner, startup=startup)
    start = timezone.now()
    for n in range(45):
        MentorMessage.objects.create(
            thread=thread, role="user", content=f"m{n}", created_at=start + timedelta(seconds=n)
        )
    found, cursor = [], None
    for size in (20, 20, 5):
        page = history(client, startup, limit=20, **({"cursor": cursor} if cursor else {})).json()
        assert len(page["results"]) == size
        found += [m["content"] for m in page["results"]]
        cursor = page["next_cursor"]
    assert cursor is None and found == [f"m{n}" for n in reversed(range(45))]
    assert list(fields(history(client, startup, limit=101))) == ["limit"]
    assert history(api(other_founder), startup).status_code == 404


def test_ment_t38_history_is_on_the_server(owner, client, startup):
    thread = MentorThread.objects.create(founder=owner, startup=startup)
    now = timezone.now()
    for n in range(6):
        MentorMessage.objects.create(thread=thread, role="user", content=str(n), created_at=now)
    first = history(client, startup).json()
    again = history(api(owner), startup).json()
    assert first == again and len(first["results"]) == 6


def test_ment_t39_history_shapes(ai, client, startup):
    ai.answers = [reply(STEPS[:2])]
    sent = ask(client, startup)
    assistant, user = history(client, startup).json()["results"]
    assert user == sent["user_message"] and assistant == sent["message"]
    assert (user["route"], user["steps"], user["ai_generated"]) == (None, [], False)
    assert user["confidence"] is None and user["citations"] == [] and user["advisory_scope"] is None
    assert len(assistant["steps"]) == 2 and assistant["citations"]


def test_ment_t40_payload(ai, owner, client):
    startup = make_startup(owner, tagline="SECRET tagline", funding_ask_minor=123456789)
    thread = MentorThread.objects.create(founder=owner, startup=startup)
    start = timezone.now() - timedelta(hours=1)
    for n in range(14):
        role = "assistant" if n % 2 else "user"
        MentorMessage.objects.create(
            thread=thread, role=role, content=f"{n}:" + "x" * 2000, created_at=start + timedelta(seconds=n)
        )
    ask(client, startup)
    payload = ai.payloads()[0]
    assert [m["content"].split(":")[0] for m in payload["history"]] == [str(n) for n in range(4, 14)]
    assert all(len(m["content"]) == 1500 and set(m) == {"role", "content"} for m in payload["history"])
    assert payload["startup_profile"] == {"name": startup.name, "industry": "ecommerce", "stage": "mvp"}
    assert payload["prompt_version"] == "v3" and payload["startup_id"] == str(startup.pk)
    assert "SECRET" not in str(payload) and "123456789" not in str(payload) and "collections" not in payload


def test_ment_t41_event(client, startup):
    message = ask(client, startup)["message"]
    event = OutboxEvent.objects.get(type="mentor.answered")
    assert event.dedupe_key == f"mentor.answered:{message['id']}"
    thread = MentorThread.objects.get()
    assert event.payload == {
        "thread_id": str(thread.pk),
        "message_id": message["id"],
        "startup_id": str(startup.pk),
    }


def test_ment_t42_throttle(client, startup, settings):
    assert settings.THROTTLE_AI_USER == "30/min"
    codes = [post(client, startup, "").status_code for _ in range(31)]
    assert codes == [400] * 30 + [429]
    limited = post(client, startup)
    assert code(limited) == "rate_limited"
    assert history(client, startup).status_code == 200


def test_ment_t43_openapi():
    paths = api().get(f"{API}/schema?format=json").json()["paths"]
    expected = {
        ("/mentor/{startup_id}/messages", "post"): {"201", "400", "403", "404", "409", "429", "502", "503"},
        ("/mentor/{startup_id}/history", "get"): {"200", "403", "404"},
        ("/mentor/{startup_id}/action-items", "get"): {"200", "400", "403", "404"},
        ("/mentor/{startup_id}/action-items/{item_id}", "patch"): {"200", "400", "403", "404", "409"},
        ("/admin/kb/documents", "get"): {"200", "400", "403"},
        ("/admin/kb/documents", "post"): {"201", "400", "403", "404", "409"},
        ("/admin/kb/documents/{kb_document_id}", "delete"): {"204", "400", "403", "404", "503"},
    }
    for (path, method), statuses in expected.items():
        responses = paths[f"/api/v1{path}"][method]["responses"]
        assert statuses <= set(responses), (path, method, set(responses))
        for status in statuses - {"204"}:
            content = responses[status]["content"]
            assert any(body.get("examples") for body in content.values()), (path, method, status)
    assert "text/event-stream" in paths["/api/v1/mentor/{startup_id}/messages"]["post"]["responses"]["200"]["content"]


def test_ment_t44_logs(ai, client, startup, json_logs):
    ai.answers = [reply(answer="Quokka answer")]
    ask(client, startup, "Quokka question")
    (line,) = [entry for entry in json_logs if entry["event"] == "mentor.answered"]
    assert line["route"] == "kb" and line["confidence"] == 0.813
    assert (line["usage_in"], line["usage_out"], line["chunk_count"]) == (100, 20, 1)
    assert_no_text_leak(json_logs, "Quokka", "Interview 10")


@pytest.mark.django_db(transaction=True)
def test_ment_t36_two_threads_get_one_answer(ai):
    owner = founder()
    startup = make_startup(owner)
    MentorThread.objects.create(founder=owner, startup=startup)
    inside, finish, results = threading.Event(), threading.Event(), []

    def slow(body):
        inside.set()
        assert finish.wait(20)
        return reply()

    def first():
        try:
            results.append(post(api(owner), startup).status_code)
        finally:
            connection.close()

    ai.answers = [slow]
    thread = threading.Thread(target=first)
    thread.start()
    assert inside.wait(20)
    second = post(api(owner), startup)
    finish.set()
    thread.join(20)
    assert code(second) == "turn_in_progress" and results == [201] and MentorMessage.objects.count() == 2
