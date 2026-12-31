# mypy: ignore-errors
# ruff: noqa: S101
"""Shared helpers for the MENT tests (docs/08-ment/tests/README.md section 1)."""

import io
import itertools
import json
import textwrap
import uuid
from typing import Any

from rest_framework.test import APIClient

from crowdraise.accounts.models import Role
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory, UserFactory, force_mfa
from crowdraise.events.models import OutboxEvent
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread
from crowdraise.notifications.models import Notification
from crowdraise.platform import providers
from crowdraise.startups.models import Startup

API = "/api/v1"
KB = f"{API}/admin/kb/documents"
ANSWER = "/v1/mentor/answer"
MEMORY = "/v1/mentor/memory"
QUESTION = "How do I run customer discovery interviews?"
_seq = itertools.count(1)

STEP = {"text": "Interview 10 customers this week", "measurable_outcome": "10 interviews logged by Friday"}
# Far enough apart that de-duplication never links them.
STEPS = [
    STEP,
    {"text": "Publish a pricing page", "measurable_outcome": "1 page live by Monday"},
    {"text": "Draft a hiring plan for two engineers", "measurable_outcome": "2 role descriptions written"},
    {"text": "Set up a weekly metrics dashboard", "measurable_outcome": "5 metrics tracked"},
    {"text": "Email last month's churned accounts", "measurable_outcome": "8 emails sent"},
]


class FakeAI:
    """Answers for the AI service: scripted mentor outputs plus a small in-memory `kb_global`/startup index."""

    def __init__(self) -> None:
        self.client = providers.get("llm")
        self.answers: list[Any] = []
        self.summaries: list[Any] = []
        self.chunks: dict[tuple[str, str], str] = {}
        fake = self.client.__wrapped__  # the breaker proxy hides private names
        original = fake._default

        def default(path: str, body: dict[str, Any]) -> Any:
            if path == "/v1/rag/index":
                self.chunks[(body["collection"], body["source_key"])] = body["text"]
                return {"chunk_count": max(1, len(body["text"]) // 800), "replaced_chunks": 0}
            if path == "/v1/rag/delete":
                gone = [
                    key
                    for key in self.chunks
                    if key[0] == body["collection"] and (body["drop_collection"] or key[1] == body["source_key"])
                ]
                for key in gone:
                    del self.chunks[key]
                return {"deleted_chunks": len(gone)}
            queue = {ANSWER: self.answers, MEMORY: self.summaries}.get(path)
            if queue:
                item = queue.pop(0)
                item = item(body) if callable(item) else item
                if isinstance(item, Exception):
                    raise item
                return item
            return original(path, body)

        fake._default = default

    def payloads(self, path: str = ANSWER) -> list[dict[str, Any]]:
        return [call["json"] for _, call in self.client.calls if call["path"] == path]


def reply(steps: list[dict[str, Any]] | None = None, **over: Any) -> dict[str, Any]:
    steps = [STEP] if steps is None else steps
    return {
        "answer": "Ask about what people did last time.",
        "steps": [{"ref": None, **step} for step in steps],
        "follow_up": None,
        "route": "kb",
        "confidence": 0.8126,
        "citations": [{"type": "chunk", "ref": "kb_doc:1#0", "title": "Interviews", "snippet": "Ask about the past."}],
        "model": "claude-sonnet-5-5",
        "prompt_id": "mentor_answer",
        "prompt_version": "v3",
        "usage": {"input_tokens": 100, "output_tokens": 20},
        "ai_generated": True,
        "advisory_scope": "information_only",
        **over,
    }


def summary(text: str) -> dict[str, Any]:
    return {**reply(), "summary": text, "prompt_id": "mentor_memory", "prompt_version": "v1"}


def make_startup(owner: Any, **kw: Any) -> Startup:
    n = next(_seq)
    fields = {"name": f"HandyLoop {n}", "industry": "ecommerce", "stage": "mvp", **kw}
    return Startup.objects.create(owner=owner, slug=f"ment-{n}-{uuid.uuid4().hex[:6]}", **fields)


def api(user: Any = None) -> APIClient:
    client = APIClient(HTTP_HOST="localhost", raise_request_exception=False)
    if user is not None:
        if user.role == Role.ADMIN:
            force_mfa(client, user)
        else:
            client.force_authenticate(user)
    return client


def founder(**kw: Any) -> Any:
    return UserFactory(role=Role.FOUNDER, **kw)


def monitoring_admin(**kw: Any) -> Any:
    return AdminFactory(permissions=["monitoring"], **kw)


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def fields(response: Any) -> dict[str, Any]:
    assert response.status_code == 400, response.content
    assert code(response) == "validation_error"
    return dict(response.json()["error"]["details"]["fields"])


def kb_file(
    admin: Any, content: bytes | str, name: str = "notes.md", kind: str = "kb_source", mime: str = "text/markdown"
) -> Document:
    data = content.encode() if isinstance(content, str) else content
    document = storage.put_bytes(admin, kind, name, data, mime)
    Document.objects.filter(pk=document.pk).update(scan_status=Document.ScanStatus.CLEAN)
    document.refresh_from_db()
    return document


def kb_body(document: Any, **over: Any) -> dict[str, Any]:
    return {
        "document_id": str(getattr(document, "pk", document)),
        "title": "Zebra title",
        "source": "Zebra source",
        "topic": "pmf",
        "reason": "Zebra reason",
        **over,
    }


def text(marker: str = "Zebra body", size: int = 400) -> str:
    line = f"{marker} explains one idea about talking to customers. "
    return (line * (size // len(line) + 1))[:size].strip()


def make_pdf(content: str, password: str | None = None) -> bytes:
    from reportlab.lib.pdfencrypt import StandardEncryption
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, encrypt=StandardEncryption(password) if password else None)
    for row, line in enumerate(textwrap.wrap(content, 80)):
        page.drawString(40, 800 - row * 14, line)
    page.rect(40, 40, 100, 100, fill=1)
    page.save()
    return buffer.getvalue()


def make_docx(content: str) -> bytes:
    from docx import Document as Docx

    buffer = io.BytesIO()
    document = Docx()
    document.add_paragraph(content)
    document.add_table(rows=1, cols=1).cell(0, 0).text = "Table cell text"
    document.save(buffer)
    return buffer.getvalue()


def post(client: APIClient, startup: Any, content: Any = QUESTION, accept: str = "application/json") -> Any:
    return client.post(
        f"{API}/mentor/{getattr(startup, 'pk', startup)}/messages",
        {"content": content},
        format="json",
        HTTP_ACCEPT=accept,
    )


def ask(client: APIClient, startup: Any, content: str = QUESTION) -> dict[str, Any]:
    response = post(client, startup, content)
    assert response.status_code == 201, response.content
    return dict(response.json())


def ask_sse(client: APIClient, startup: Any, content: str = QUESTION) -> tuple[Any, list[tuple[str, Any]]]:
    response = post(client, startup, content, "text/event-stream")
    assert response.status_code == 200, response.content
    raw = b"".join(response.streaming_content).decode()
    events = []
    for frame in raw.strip().split("\n\n"):
        name, data = frame.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return response, events


def items_url(startup: Any, item: Any = None) -> str:
    base = f"{API}/mentor/{startup.pk}/action-items"
    return f"{base}/{getattr(item, 'pk', item)}" if item else base


def make_item(owner: Any, startup: Any, content: str = "An old step", **over: Any) -> MentorActionItem:
    """An item with its own source message. `created_at` is set with an update because it is `auto_now_add`."""
    thread, _ = MentorThread.objects.get_or_create(founder=owner, startup=startup)
    message = MentorMessage.objects.create(thread=thread, role="assistant", content="x", ai_generated=True)
    created_at = over.pop("created_at", None)
    item = MentorActionItem.objects.create(
        founder=owner, startup=startup, source_message=message, text=content, measurable_outcome="1 done", **over
    )
    if created_at:
        MentorActionItem.objects.filter(pk=item.pk).update(created_at=created_at)
        item.refresh_from_db()
    return item


def nothing_stored(startup: Any) -> bool:
    return (
        not MentorMessage.objects.filter(thread__startup=startup).exists()
        and not MentorActionItem.objects.filter(startup=startup).exists()
        and not MentorThread.objects.filter(startup=startup, last_message_at__isnull=False).exists()
        and not OutboxEvent.objects.filter(type="mentor.answered").exists()
    )


def assert_no_text_leak(json_logs: list[dict[str, Any]], *texts: str) -> None:
    stored = {
        "logs": json.dumps(json_logs),
        "audit": json.dumps(list(AuditLog.objects.values_list("data", flat=True))),
        "outbox": json.dumps(list(OutboxEvent.objects.values_list("payload", flat=True))),
        "notifications": json.dumps(list(Notification.objects.values()), default=str),
    }
    for value in texts:
        for place, content in stored.items():
            assert value not in content, f"{value!r} found in {place}"
