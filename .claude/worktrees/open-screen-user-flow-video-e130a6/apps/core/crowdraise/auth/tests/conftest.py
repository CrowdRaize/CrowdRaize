"""Fixtures shared by the AUTH tests (real Postgres and Redis, fake providers)."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from unittest import mock

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.auth import tasks as auth_tasks
from crowdraise.auth.models import AdminProfile
from crowdraise.auth.tests.factories import PASSWORD
from crowdraise.events import testing as events_testing
from crowdraise.events.models import OutboxEvent
from crowdraise.notifications import services as notification_services
from crowdraise.notifications import tasks as notification_tasks
from crowdraise.notifications.providers_email import FakeEmail
from crowdraise.platform import rt
from crowdraise.platform.providers import testing as provider_testing
from crowdraise.platform.tests.pipeline.conftest import core_server, gateway, open_socket  # noqa: F401 - fixtures

API = "/api/v1"


def url(path: str) -> str:
    return f"{API}/auth/{path}"


@pytest.fixture(autouse=True)
def _auth_test_settings(settings: Any) -> None:
    """The auth throttle (10/min per IP) would trip in tests that call login dozens of times; the lockout and the
    hourly mail limits are the rules under test and stay as configured. Mail goes to the in-memory fake only."""
    settings.THROTTLE_AUTH_IP = "100000/min"
    settings.THROTTLE_GLOBAL = "100000/min"
    settings.EMAIL_FAKE_SMTP = False


@pytest.fixture(autouse=True)
def _inline_tasks() -> Iterator[None]:
    """Link emails and notification deliveries run at once instead of going to a broker."""

    def send_link_email(*, args: tuple[Any, ...], **_: Any) -> None:
        auth_tasks.send_token_email_task.apply(args=args)

    def deliver(delivery_id: str) -> None:
        for attempt in range(notification_services.MAX_ATTEMPTS):
            try:
                notification_services.deliver(delivery_id, retries_so_far=attempt)
                return
            except notification_services.DeliveryRetry:
                continue

    with (
        mock.patch.object(auth_tasks.send_token_email_task, "apply_async", side_effect=send_link_email),
        mock.patch.object(notification_tasks.send_delivery, "delay", side_effect=deliver),
    ):
        yield


@pytest.fixture(autouse=True)
def realtime() -> Iterator[mock.MagicMock]:
    """`rt.publish` is recorded instead of reaching Redis Pub/Sub."""
    with mock.patch.object(rt, "publish") as patched:
        yield patched


@dataclass
class Mailbox:
    provider: FakeEmail

    @property
    def sent(self) -> list[dict[str, Any]]:
        return [payload for _, payload in self.provider.calls]

    def to(self, email: str) -> list[dict[str, Any]]:
        return [m for m in self.sent if m["to"].lower() == email.lower()]

    def subjects(self, email: str) -> list[str]:
        return [m["subject"] for m in self.to(email)]

    def link_tokens(self, email: str, path: str) -> list[str]:
        """The raw tokens of every `<frontend>/<path>?token=...` link sent to `email`, oldest first."""
        pattern = re.compile(re.escape(path) + r"\?token=([A-Za-z0-9_-]+)")
        return [m.group(1) for mail in self.to(email) if (m := pattern.search(mail["text"]))]

    def last_token(self, email: str, path: str) -> str:
        tokens = self.link_tokens(email, path)
        assert tokens, f"no {path} link was sent to {email}"
        return tokens[-1]


@pytest.fixture
def mailbox() -> Iterator[Mailbox]:
    fake = FakeEmail()
    with provider_testing.override("email", fake):
        yield Mailbox(fake)


@pytest.fixture
def drain() -> Any:
    """Run the outbox handlers (notifications, emails) now."""
    return events_testing.drain


def make_api(client: str | None = "web") -> APIClient:
    api = APIClient()
    if client:
        api.defaults["HTTP_X_CLIENT"] = client
    return api


@pytest.fixture
def api() -> APIClient:
    return make_api("web")


@pytest.fixture
def mobile() -> APIClient:
    return make_api("mobile")


def bearer(api_client: APIClient, token: str) -> APIClient:
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client


def login(api_client: APIClient, email: str, password: str) -> Any:
    return api_client.post(url("login"), {"email": email, "password": password}, format="json")


def signed_in(user_email: str, password: str, client: str = "web") -> tuple[APIClient, dict[str, Any]]:
    """A fresh client that has logged in; the Authorization header is set."""
    fresh = make_api(client)
    response = login(fresh, user_email, password)
    assert response.status_code == 200, response.content
    body = response.json()
    if body.get("mfa_required"):  # an enrolled admin: finish with the current authenticator code
        profile = AdminProfile.objects.get(user__email__iexact=user_email)
        response = fresh.post(
            url("login/mfa"), {"mfa_token": body["mfa_token"], "code": totp_now(profile.user)}, format="json"
        )
        assert response.status_code == 200, response.content
        body = response.json()
    bearer(fresh, body["access_token"])
    return fresh, body


def totp_now(admin: Any, *, now: float | None = None) -> str:
    """The admin's current authenticator code (`now` is a Unix time for time travel)."""
    from crowdraise.auth import mfa

    profile = AdminProfile.objects.get(user=admin)
    assert profile.totp_secret, "the admin has no authenticator secret"
    return mfa.current_code(profile.totp_secret, now=now)


def admin_session(admin: Any, password: str = PASSWORD) -> APIClient:
    """A client signed in as an enrolled admin through both steps (its session has `mfa=True`)."""
    client, _ = signed_in(admin.email, password)
    return client


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


@pytest.fixture
def audit_rows() -> Any:
    def find(action: str) -> list[AuditLog]:
        return list(AuditLog.objects.filter(action=action).order_by("seq"))

    return find


@pytest.fixture
def outbox_types() -> Any:
    def types() -> list[str]:
        return list(OutboxEvent.objects.order_by("created_at").values_list("type", flat=True))

    return types


def assert_rows_have_no_pii(rows: list[AuditLog]) -> None:
    for row in rows:
        assert_no_pii(row.data)


def assert_no_secrets(caplog: Any, json_logs: list[dict[str, Any]], *secrets: str) -> None:
    """No raw token, password or code appears in anything that was logged."""
    text = caplog.text + "\n".join(str(line) for line in json_logs)
    for secret in secrets:
        assert secret not in text, "a secret was written to the logs"


@pytest.fixture(autouse=True)
def _clean_cache() -> Iterator[None]:
    cache.clear()
    yield
    cache.clear()
