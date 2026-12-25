"""AUTH-F08 tests (test README section 5, Core side and end to end): `tv` in `/internal/rt/authorize`, and a real
gateway process that closes sockets when sessions end."""

import json
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from django.test import Client

from crowdraise.accounts.models import User, UserStatus
from crowdraise.auth.tests.conftest import totp_now
from crowdraise.auth.tests.factories import PASSWORD, AdminFactory, UserFactory
from crowdraise.platform import service_jwt
from crowdraise.platform.tests.pipeline.conftest import CoreServer, Service, Socket

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def realtime() -> None:
    """Overrides the auth conftest's mock: these tests publish through the real Redis."""


def authorize(user_id: UUID, channel: str, **extra: Any) -> dict[str, Any]:
    token = service_jwt.mint("realtime", "core", "system", "auth-t58-0001")
    body = json.dumps({"user_id": str(user_id), "channel": channel, **extra})
    response = Client().post(
        "/internal/rt/authorize",
        data=body,
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    answer: dict[str, Any] = response.json()
    return answer


def test_auth_t58_core_checks_the_token_version() -> None:
    user = UserFactory(token_version=4)
    channel = f"user:{user.pk}"
    assert authorize(user.pk, channel, tv=4) == {"allowed": True}
    assert authorize(user.pk, channel, tv=3) == {"allowed": False, "reason": "token_revoked"}
    assert authorize(user.pk, channel) == {"allowed": True}  # tv is optional within one deploy
    assert authorize(user.pk, f"user:{UserFactory().pk}", tv=4) == {"allowed": False}  # someone else's channel


def test_auth_t58_inactive_users_are_refused_and_unknown_users_are_not_revoked() -> None:
    suspended = UserFactory(suspended=True)
    assert authorize(suspended.pk, f"user:{suspended.pk}", tv=0) == {"allowed": False}
    deactivated = UserFactory(deactivated=True)
    assert authorize(deactivated.pk, f"user:{deactivated.pk}", tv=0) == {"allowed": False}
    ghost = UUID(int=1)
    assert authorize(ghost, f"user:{ghost}", tv=0) == {"allowed": False}


def web_login(core: CoreServer, email: str, client: str = "mobile") -> dict[str, Any]:
    response = httpx.post(
        f"{core.url}/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"X-Client": client},
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    if body.get("mfa_required"):  # an enrolled admin: the second step with the current authenticator code
        user = User.objects.get(email=email)
        second = httpx.post(
            f"{core.url}/api/v1/auth/login/mfa",
            json={"mfa_token": body["mfa_token"], "code": totp_now(user)},
            headers={"X-Client": client},
        )
        assert second.status_code == 200, second.text
        body = second.json()
    return body


def wait_closed(socket: Socket, timeout: float = 5.0) -> float:
    """Seconds until the socket closes (messages other than the close are skipped)."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        message = socket.receive(timeout=0.2)
        if message is None and socket.close_code is not None:
            return time.monotonic() - started
    pytest.fail("the socket was never closed")


def test_auth_t60_logout_all_closes_the_socket(
    core_server: CoreServer, gateway: Service, open_socket: Callable[..., Socket], settings: Any
) -> None:
    settings.THROTTLE_AUTH_IP = "100000/min"
    user = UserFactory()
    session = web_login(core_server, user.email)
    own = open_socket(gateway.url, f"user:{user.pk}", session["access_token"], wait=True)
    dash = open_socket(gateway.url, f"dashboard:{user.pk}", session["access_token"], wait=True)
    response = httpx.post(
        f"{core_server.url}/api/v1/auth/logout-all",
        headers={"Authorization": f"Bearer {session['access_token']}", "X-Client": "mobile"},
    )
    assert response.status_code == 204
    elapsed = wait_closed(own)
    assert own.close_code == 4401 and elapsed < 2.0
    wait_closed(dash)
    assert dash.close_code == 4401
    # the old token no longer gets in: Core answers token_revoked and the gateway closes with 4401
    again = open_socket(gateway.url, f"user:{user.pk}", session["access_token"])
    wait_closed(again)
    assert again.close_code == 4401


def test_auth_t60_suspension_closes_the_socket(
    core_server: CoreServer, gateway: Service, open_socket: Callable[..., Socket], settings: Any
) -> None:
    settings.THROTTLE_AUTH_IP = "100000/min"
    admin = AdminFactory(permissions=["accounts"])
    target = UserFactory()
    victim = web_login(core_server, target.email)
    boss = web_login(core_server, admin.email, "web")
    socket = open_socket(gateway.url, f"user:{target.pk}", victim["access_token"], wait=True)
    response = httpx.post(
        f"{core_server.url}/api/v1/admin/users/{target.pk}/suspend",
        json={"reason": "End to end"},
        headers={"Authorization": f"Bearer {boss['access_token']}"},
    )
    assert response.status_code == 200, response.text
    wait_closed(socket)
    assert socket.close_code == 4401
    target.refresh_from_db()
    assert target.status == UserStatus.SUSPENDED
    refused = httpx.post(
        f"{core_server.url}/api/v1/auth/login",
        json={"email": target.email, "password": PASSWORD},
        headers={"X-Client": "mobile"},
    )
    assert refused.status_code == 403
