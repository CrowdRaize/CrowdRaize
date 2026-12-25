"""The `email` provider: Resend over HTTPS (real) and a recording fake that can also relay to Mailpit over SMTP."""

import smtplib
import uuid
from email.message import EmailMessage
from typing import Any

import httpx
from django.conf import settings

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError

RESEND_URL = "https://api.resend.com/emails"


class EmailProvider:
    def send(self, to: str, subject: str, text: str, html: str) -> str:
        """Send one message and return the provider's message id."""
        raise NotImplementedError


class FakeEmail(EmailProvider):
    """Records every message in `calls`; with `EMAIL_FAKE_SMTP=true` it also sends to `SMTP_HOST:SMTP_PORT`."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def send(self, to: str, subject: str, text: str, html: str) -> str:
        self.calls.append(("send", {"to": to, "subject": subject, "text": text, "html": html}))
        if settings.EMAIL_FAKE_SMTP:
            message = EmailMessage()
            message["From"], message["To"], message["Subject"] = settings.EMAIL_FROM, to, subject
            message.set_content(text)
            message.add_alternative(html, subtype="html")
            try:
                with smtplib.SMTP(str(settings.SMTP_HOST), int(settings.SMTP_PORT), timeout=5) as smtp:
                    smtp.send_message(message)
            except OSError as exc:
                raise ProviderError("SMTP server is unreachable") from exc
        return f"fake-{uuid.uuid4()}"


class ResendEmail(EmailProvider):
    def __init__(self) -> None:
        self._http = providers.http_client("email")

    def send(self, to: str, subject: str, text: str, html: str) -> str:
        key = str(settings.RESEND_API_KEY)
        if not key:
            raise ProviderError("RESEND_API_KEY is not set")
        try:
            response = self._http.post(
                RESEND_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"from": settings.EMAIL_FROM, "to": [to], "subject": subject, "text": text, "html": html},
            )
        except httpx.HTTPError as exc:
            raise ProviderError("Resend is unreachable") from exc
        if response.status_code >= 300:
            raise ProviderError(f"Resend answered {response.status_code}")
        try:
            return str(response.json()["id"])
        except (ValueError, KeyError, TypeError):
            raise ProviderError("Resend sent an unreadable answer") from None


def register_provider() -> None:
    providers.register("email", interface=EmailProvider, real=ResendEmail, fake=FakeEmail, timeout_s=10.0)
