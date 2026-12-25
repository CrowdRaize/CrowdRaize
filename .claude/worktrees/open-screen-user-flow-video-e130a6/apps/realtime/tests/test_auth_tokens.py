"""AUTH-F08 tests (test README section 5, gateway side): access-token checks, `tv`, revocation fan-out."""

import json
import time
from typing import Any
from uuid import UUID, uuid4

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import message, user_token
from tests.test_gateway import Publisher, Served, close_code, connect

REVOKED = json.dumps({"channel": "x", "type": "session.revoked", "data": {"reason": "logout_all"}, "ts": "t"})


def wait_until_subscribed(publisher: Publisher, channel: str) -> None:
    time.sleep(0.4)  # the gateway subscribes right after the handshake


def test_auth_t56_valid_token_connects_and_receives(served: Served, user_id: UUID, publisher: Publisher) -> None:
    client, core = served()
    channel = f"user:{user_id}"
    with connect(client, channel, user_token(user_id, tv=3)) as socket:
        assert socket.accepted_subprotocol == "bearer"
        wait_until_subscribed(publisher, channel)
        publisher(channel, message(channel, 7))
        assert socket.receive_text() == message(channel, 7)
    assert core.calls[0]["body"]["tv"] == 3


@pytest.mark.parametrize(
    "case",
    [
        "wrong_key",
        "no_tv",
        "no_fam",
        "no_jti",
        "no_iat",
        "typ_refresh",
        "expired",
        "iat_in_future",
        "tv_not_int",
    ],
)
def test_auth_t57_bad_tokens_close_4401(served: Served, user_id: UUID, case: str) -> None:
    client, _ = served()
    now = int(time.time())
    tokens = {
        "wrong_key": user_token(user_id, key="another-key-another-key-another-key-1234"),
        "no_tv": user_token(user_id, tv=None),
        "no_fam": user_token(user_id, fam=None),
        "no_jti": user_token(user_id, jti=None),
        "no_iat": user_token(user_id, iat=None),
        "typ_refresh": user_token(user_id, typ="refresh"),
        "expired": user_token(user_id, exp=now - 60, iat=now - 120),
        "iat_in_future": user_token(user_id, iat=now + 3600, exp=now + 7200),
        "tv_not_int": user_token(user_id, tv="3"),
    }
    assert close_code(client, f"user:{user_id}", tokens[case]) == 4401


def test_auth_t57_small_clock_skew_in_iat_is_tolerated(served: Served, user_id: UUID) -> None:
    client, _ = served()
    token = user_token(user_id, iat=int(time.time()) + 5)
    with connect(client, f"user:{user_id}", token) as socket:
        socket.send_text(json.dumps({"type": "pong"}))


def test_auth_t58_stale_token_version_closes_4401_not_4403(served: Served, user_id: UUID) -> None:
    client, core = served()
    core.answer = lambda body: body["tv"] == 5
    core.reason = lambda body: None if body["tv"] == 5 else "token_revoked"
    assert close_code(client, f"user:{user_id}", user_token(user_id, tv=4)) == 4401
    core.reason = lambda body: None  # a plain refusal stays 4403
    assert close_code(client, f"user:{user_id}", user_token(user_id, tv=4)) == 4403


def test_auth_t59_session_revoked_closes_every_socket_of_the_user(
    served: Served, user_id: UUID, publisher: Publisher
) -> None:
    client, _ = served()
    other = uuid4()
    own, dash = f"user:{user_id}", f"dashboard:{user_id}"
    started = 0.0
    with (
        connect(client, own, user_token(user_id)) as user_socket,
        connect(client, dash, user_token(user_id)) as dash_socket,
        connect(client, f"user:{other}", user_token(other)) as other_socket,
    ):
        time.sleep(0.5)
        started = time.monotonic()
        publisher(own, REVOKED)
        assert json.loads(user_socket.receive_text())["type"] == "session.revoked"  # delivered before the close
        with pytest.raises(WebSocketDisconnect) as first:
            user_socket.receive_text()
        with pytest.raises(WebSocketDisconnect) as second:
            dash_socket.receive_text()
        elapsed = time.monotonic() - started
        assert (first.value.code, second.value.code) == (4401, 4401)
        assert elapsed < 2.0
        publisher(f"user:{other}", message(f"user:{other}", 1))
        assert other_socket.receive_text() == message(f"user:{other}", 1)  # another user is untouched


def test_auth_t59_a_later_connection_by_the_same_user_is_still_closed(
    served: Served, user_id: UUID, publisher: Publisher
) -> None:
    client, _ = served()
    with connect(client, f"user:{user_id}", user_token(user_id)) as socket:
        time.sleep(0.4)
        publisher(f"user:{user_id}", REVOKED)
        socket.receive_text()
        with pytest.raises(WebSocketDisconnect):
            socket.receive_text()
    with connect(client, f"dashboard:{user_id}", user_token(user_id)) as again:  # new socket: the listener still works
        time.sleep(0.4)
        publisher(f"user:{user_id}", REVOKED)
        with pytest.raises(WebSocketDisconnect) as closed:
            again.receive_text()
        assert closed.value.code == 4401


def test_auth_t59_no_token_text_in_the_logs(served: Served, user_id: UUID, capsys: Any) -> None:
    client, _ = served()
    token = user_token(user_id, key="x" * 40)
    close_code(client, f"user:{user_id}", token)
    out = capsys.readouterr().out
    assert token not in out and "rt.auth_failed" in out
