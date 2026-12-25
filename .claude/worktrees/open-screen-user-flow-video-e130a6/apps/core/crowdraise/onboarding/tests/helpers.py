# mypy: ignore-errors
"""Shared helpers for the ONBD tests (docs/03-onbd/tests/README.md section 1)."""

from typing import Any

from crowdraise.accounts.models import Role, UserStatus
from crowdraise.auth.tests.conftest import signed_in
from crowdraise.auth.tests.factories import PASSWORD, UserFactory
from crowdraise.events.models import OutboxEvent

API = "/api/v1/onboarding"


def user_in(status: str = UserStatus.PENDING_ONBOARDING, role: str = Role.FOUNDER, **fields: Any) -> Any:
    return UserFactory(role=role, status=status, **fields)


def api(user: Any) -> Any:
    client, _ = signed_in(user.email, PASSWORD)
    return client


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def details(response: Any) -> dict[str, Any]:
    return dict(response.json()["error"].get("details") or {})


def events_of(event_type: str) -> list[dict[str, Any]]:
    return [e.payload for e in OutboxEvent.objects.filter(type=event_type).order_by("created_at")]


FOUNDER_BASICS = {
    "full_name": "Ada Founder",
    "country": "US",
    "state": "CA",
    "date_of_birth": "1990-01-15",
}
FOUNDER_BACKGROUND = {
    "headline": "Fintech builder",
    "background": "Ten years in payments.",
    "skills": ["Python", "sales"],
}
INVESTOR_PREFS = {
    "industries": ["fintech", "saas"],
    "stages": ["mvp"],
    "ticket_min_minor": 2_500_000,
    "ticket_max_minor": 25_000_000,
    "risk_appetite": "medium",
}
INVESTOR_BACKGROUND = {"background": "Angel investor.", "investor_type": "angel"}


def llm() -> Any:
    from crowdraise.platform import providers

    return providers.get("llm").__wrapped__


def gateway(output: Any) -> dict[str, Any]:
    return {
        "output": output,
        "model": "claude-sonnet-5-5",
        "prompt_id": "onboarding_interview",
        "prompt_version": "v1",
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "ai_generated": True,
        "advisory_scope": None,
    }


def jpeg(width: int = 1200, height: int = 800, *, blank: bool = False) -> bytes:
    """A JPEG that passes the non-AI legibility check (not blank, at least 1000x600)."""
    import io
    import random

    from PIL import Image

    image = Image.new("RGB", (width, height), (240, 240, 240))
    if not blank:
        rng = random.Random(width * height)  # noqa: S311
        pixels = image.load()
        for _ in range(width * height // 6):
            pixels[rng.randrange(width), rng.randrange(height)] = (
                rng.randrange(256),
                rng.randrange(256),
                rng.randrange(256),
            )
    out = io.BytesIO()
    image.save(out, "JPEG", quality=70)
    return out.getvalue()


CV_TEXT = (
    "Ada Founder. Senior product leader with ten years in payments. Built and sold two fintech startups. "
    "Skills: Python, go-to-market, payments. Education: State University BSc."
)


def pdf_cv(text: str = CV_TEXT) -> bytes:
    import io

    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    pdf = canvas.Canvas(out)
    y = 800
    for line in [text[i : i + 90] for i in range(0, len(text), 90)]:
        pdf.drawString(40, y, line)
        y -= 14
        if y < 40:
            pdf.showPage()
            y = 800
    pdf.save()
    return out.getvalue()


def image_only_pdf() -> bytes:
    import io

    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    pdf = canvas.Canvas(out)
    pdf.rect(50, 50, 200, 200, fill=1)
    pdf.save()
    return out.getvalue()


def docx_cv(text: str = CV_TEXT, table_text: str = "Table skill: Kubernetes") -> bytes:
    import io

    from docx import Document as DocxDocument

    document = DocxDocument()
    document.add_paragraph(text)
    table = document.add_table(rows=1, cols=1)
    table.rows[0].cells[0].text = table_text
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def upload_doc(user: Any, kind: str, data: bytes, mime: str, *, scan: bool = True) -> Any:
    """A stored document owned by `user`; with `scan=True` the (fake) scanner has marked it clean."""
    from crowdraise.files import storage
    from crowdraise.files.models import Document
    from crowdraise.files.tasks import scan_document

    document = storage.put_bytes(user, kind, f"{kind}.bin", data, mime)
    if scan:
        scan_document.apply(args=(str(document.pk),))
    return Document.objects.get(pk=document.pk)


BASICS_FULL = {"country": "US", "state": "CA", "date_of_birth": "1990-01-15", "phone": "+14155550100"}
FULL = {
    "founder": {
        **BASICS_FULL,
        "headline": "Fintech builder",
        "background": "Ten years in payments.",
        "skills": ["Python", "sales"],
        "education": [{"institution": "State University", "degree": "BSc", "year": 2012}],
        "startup_history": [],
        "links": {"github": "https://github.com/ada"},
    },
    "investor": {
        **BASICS_FULL,
        "background": "Angel investor.",
        "investor_type": "angel",
        **INVESTOR_PREFS,
        "currency": "USD",
        "portfolio_history": [{"company": "Example Payments", "year": 2020}],
    },
    "engineer": {
        **BASICS_FULL,
        "headline": "Backend engineer",
        "background": "Ten years of services.",
        "skills": ["Python", "Go"],
        "links": {"github": "https://github.com/eng"},
    },
}


def complete_profile(user: Any) -> Any:
    """Fill every field of the user's role through the service, so completeness is 100."""
    from crowdraise.onboarding import profiles

    return profiles.update_profile(user, dict(FULL[user.role]), actor=user)


def logs_and_rows(caplog: Any) -> str:
    """Everything that could leak: captured logs, audit data, outbox payloads and notifications as one string."""
    import json

    from crowdraise.audit.models import AuditLog
    from crowdraise.notifications.models import Notification

    parts = [caplog.text]
    parts += [json.dumps(r.data, default=str) for r in AuditLog.objects.all()]
    parts += [json.dumps(e.payload, default=str) for e in OutboxEvent.objects.all()]
    parts += [f"{n.title} {n.body} {n.path}" for n in Notification.objects.all()]
    return "\n".join(parts)
