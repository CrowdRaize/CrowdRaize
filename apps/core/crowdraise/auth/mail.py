"""Link emails (verify, reset, invite). They bypass `notify()` on purpose: its payload is stored in the outbox and the
delivery tables, and a live login link must never sit in the database (A-34). The raw token travels encrypted in the
Celery message for the seconds between commit and send."""

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string

from crowdraise.accounts.models import User
from crowdraise.auth.models import EmailToken
from crowdraise.platform import crypto, providers

AAD = b"auth.email_token"
RETRY_COUNTDOWNS = (60, 300, 900)
TASK_NAME = "crowdauth.send_token_email"


@dataclass(frozen=True)
class TokenEmail:
    subject: str
    body: str
    path: str  # frontend route; the raw token is appended as `?token=`


# AUTH-F05 and AUTH-F10 add their purposes here.
TOKEN_EMAILS: dict[str, TokenEmail] = {
    EmailToken.Purpose.VERIFY_EMAIL: TokenEmail(
        "Verify your email",
        "Confirm your email address to finish creating your CrowdRaise account. The link works for 24 hours.",
        "/verify-email",
    ),
    EmailToken.Purpose.RESET_PASSWORD: TokenEmail(
        "Reset your password",
        "Use this link to choose a new CrowdRaise password. It works for 1 hour and only once. "
        "If you didn't ask for this, you can ignore this email.",
        "/reset-password",
    ),
    EmailToken.Purpose.ADMIN_INVITE: TokenEmail(
        "You're invited to the CrowdRaise Admin Panel",
        "A Super Admin invited you to help run CrowdRaise. Set your password with this link within 72 hours, "
        "then set up your authenticator app.",
        "/admin/accept-invite",
    ),
}


def send_token_email(user: User, purpose: str, raw_token: str) -> None:
    """Queue the link email once the surrounding transaction commits. Never logs the token or the link."""
    from crowdraise.auth.tasks import send_token_email_task

    if purpose not in TOKEN_EMAILS:
        raise ValueError(f"no email is defined for token purpose {purpose!r}")
    encrypted = crypto.encrypt(raw_token.encode(), aad=AAD)
    user_id = str(user.pk)
    # The celery stubs do not list `argsrepr`/`kwargsrepr`; they keep the encrypted token out of Celery's own logs.
    enqueue: Any = send_token_email_task.apply_async
    transaction.on_commit(
        lambda: enqueue(args=(user_id, purpose, encrypted), argsrepr="[redacted]", kwargsrepr="[redacted]")
    )


def deliver_token_email(user_id: str, purpose: str, encrypted_token: str) -> None:
    """Build and send one link email. Provider errors propagate so the task can retry."""
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return
    spec = TOKEN_EMAILS[purpose]
    raw = crypto.decrypt(encrypted_token, aad=AAD).decode()
    link = f"{str(settings.FRONTEND_BASE_URL).rstrip('/')}{spec.path}?token={raw}"
    context = {
        "product_name": settings.PRODUCT_NAME,
        "title": spec.subject,
        "body": spec.body,
        "link": link,
        "mandatory": True,
    }
    text = render_to_string("notifications/email.txt", context).strip()
    html = render_to_string("notifications/email.html", context)
    providers.get("email").send(user.email, spec.subject, text, html)
