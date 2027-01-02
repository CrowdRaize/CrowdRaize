"""MOB-F01: update check, devices, pushes and app links (MOB-T01 to T12)."""

from collections.abc import Iterator
from typing import Any
from unittest import mock
from uuid import uuid4

import pytest
from django.db import connection, transaction

from crowdraise import notifications
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.auth import deactivation, sessions
from crowdraise.auth.tests.conftest import error_code, make_api, signed_in, url
from crowdraise.auth.tests.factories import PASSWORD
from crowdraise.events import testing
from crowdraise.mobile import devices, versions
from crowdraise.mobile.models import Device
from crowdraise.notifications import services, tasks
from crowdraise.notifications.catalog import CATALOG, PUSH
from crowdraise.notifications.links import to_app_link
from crowdraise.notifications.models import Notification, NotificationDelivery
from crowdraise.notifications.providers_push import REJECTED, UNREGISTERED, FakePush, FcmPush
from crowdraise.platform import providers, rt
from crowdraise.platform.providers import ProviderError

pytestmark = pytest.mark.django_db(transaction=True)

CONFIG = "/api/v1/mobile/config"
DEVICES = "/api/v1/mobile/devices"
ID, MID = str(uuid4()), str(uuid4())


@pytest.fixture(autouse=True)
def _delivery() -> Iterator[None]:
    """Deliveries run at once and are tried again at once; realtime is not needed here."""

    def run(delivery_id: str) -> None:
        for attempt in range(services.MAX_ATTEMPTS):
            try:
                return services.deliver(delivery_id, retries_so_far=attempt)
            except services.DeliveryRetry:
                continue

    services.clear_push_targets()
    notifications.register_push_targets(devices.push_tokens, on_unregistered=devices.forget_tokens)
    with mock.patch.object(tasks.send_delivery, "delay", side_effect=run), mock.patch.object(rt, "publish"):
        yield


def person(email: str = "person@example.com", status: str = UserStatus.ACTIVE) -> User:
    return User.objects.create_user(email, password=PASSWORD, role=Role.FOUNDER, status=status)


def register(client: Any, token: str, **over: Any) -> Any:
    body = {"platform": "android", "fcm_token": token, "app_version": "1.2.0", "locale": "en-US", **over}
    return client.post(DEVICES, body, format="json")


def phone(user: User, token: str) -> Any:
    client, _ = signed_in(user.email, PASSWORD, "mobile")
    assert register(client, token).status_code == 200
    return client


def tell(user: User, event_type: str = "deal.created", key: str | None = None, **over: Any) -> None:
    with transaction.atomic():
        notifications.notify(
            user.pk,
            event_type,
            **{"body": "Something happened.", "path": f"/deals/{ID}", "dedupe_key": key or str(uuid4()), **over},
        )
    testing.drain()


def pushed() -> list[dict[str, Any]]:
    """What the provider received since the last look."""
    calls = providers.get("push").calls
    sent = [call for _, call in calls]
    calls.clear()
    return sent


# --- Update check -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("version", "update"),
    [
        ("1.9.0", "forced"),
        ("1.10.0-beta.2", "forced"),
        ("1.10.0", "soft"),
        ("2.0.0-rc.1", "soft"),
        ("2.0.0", "none"),
        ("2.0.0+45", "none"),
        ("2.1.0", "none"),
    ],
)
def test_mob_t01_update_check(settings: Any, version: str, update: str) -> None:
    settings.MOBILE_MIN_VERSION, settings.MOBILE_LATEST_VERSION = "1.10.0", "2.0.0"
    settings.MOBILE_STORE_URL_IOS = "https://apps.apple.com/app/id1"
    response = make_api("mobile").get(CONFIG, {"platform": "ios", "version": version})
    body = response.json()
    assert (response.status_code, body["update"], body["store_url"]) == (200, update, "https://apps.apple.com/app/id1")
    assert response["Cache-Control"] == "public, max-age=60"


def test_mob_t01_prerelease_order() -> None:
    order = ["1.0.0-2", "1.0.0-11", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-beta", "1.0.0", "1.0.1"]
    parsed = [versions.parse(text) for text in order]
    assert None not in parsed and parsed == sorted(parsed)  # type: ignore[type-var]


@pytest.mark.parametrize("query", [{"platform": "web"}, {"version": "abc"}, {"version": "1.2"}, {"version": ""}])
def test_mob_t02_bad_question(query: dict[str, str]) -> None:
    response = make_api("mobile").get(CONFIG, {"platform": "android", "version": "1.0.0", **query})
    assert (response.status_code, error_code(response)) == (400, "validation_error")


def test_mob_t02_link_hosts(settings: Any) -> None:
    settings.FRONTEND_BASE_URL, settings.S3_PUBLIC_ENDPOINT_URL = "https://app.test/", "https://files.test:9000"
    body = make_api("mobile").get(CONFIG, {"platform": "android", "version": "1.0.0"}).json()
    assert body["web_url"] == "https://app.test"
    assert {"app.test", "files.test", ".stripe.com"} <= set(body["link_hosts"])


# --- Devices ------------------------------------------------------------------------------------------------------


def test_mob_t03_same_token_updates_the_device() -> None:
    client, _ = signed_in(person().email, PASSWORD, "mobile")
    first = register(client, "token-1")
    again = register(client, "token-1", app_version="1.3.0")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert Device.objects.get().app_version == "1.3.0"


@pytest.mark.parametrize("over", [{"platform": "web"}, {"app_version": "new"}, {"fcm_token": ""}, {"locale": "e n"}])
def test_mob_t03_bad_device(over: dict[str, str]) -> None:
    client, _ = signed_in(person().email, PASSWORD, "mobile")
    assert register(
        client, **{"token": "token-1", **over} if "fcm_token" not in over else {"token": ""}
    ).status_code == (400)
    assert register(make_api("mobile"), "token-1").status_code == 401


def test_mob_t04_pending_user_can_register() -> None:
    client, _ = signed_in(person(status=UserStatus.PENDING_VERIFICATION).email, PASSWORD, "mobile")
    assert register(client, "token-1").status_code == 200


def test_mob_t05_token_moves_to_the_new_user() -> None:
    first, second = person("a@example.com"), person("b@example.com")
    phone(first, "shared")
    phone(second, "shared")
    assert Device.objects.get().user == second
    tell(first)
    assert pushed() == []
    tell(second)
    assert [call["tokens"] for call in pushed()] == [["shared"]]


def test_mob_t06_remove() -> None:
    user = person("a@example.com")
    client = phone(user, "token-1")
    one = Device.objects.get()
    other, _ = signed_in(person("b@example.com").email, PASSWORD, "mobile")
    assert other.delete(f"{DEVICES}/{one.pk}").status_code == 404
    assert client.delete(f"{DEVICES}/{one.pk}").status_code == client.delete(f"{DEVICES}/{one.pk}").status_code == 204
    tell(user)
    assert pushed() == []


def test_mob_t11_oldest_device_over_the_limit_is_revoked() -> None:
    client, _ = signed_in(person().email, PASSWORD, "mobile")
    for number in range(devices.MAX_DEVICES + 1):
        register(client, f"token-{number}")
    live = [device.fcm_token for device in Device.objects.filter(revoked_at=None)]
    assert len(live) == devices.MAX_DEVICES and "token-0" not in live


def test_mob_t12_token_is_never_readable() -> None:
    user = person()
    with mock.patch("structlog.get_logger") as logger:
        client, _ = signed_in(user.email, PASSWORD, "mobile")
        response = register(client, "secret-token")
    with connection.cursor() as cursor:
        cursor.execute("SELECT row_to_json(d)::text FROM mobile_device d")
        [[stored]] = cursor.fetchall()
    audit = str(list(AuditLog.objects.values_list("data", flat=True)))
    for text in (stored, response.content.decode(), audit, str(logger.mock_calls)):
        assert "secret-token" not in text


# --- Pushes -------------------------------------------------------------------------------------------------------


def test_mob_t07_dead_token_is_revoked_and_the_other_gets_the_push() -> None:
    user = person()
    phone(user, "alive")
    phone(user, "dead")
    providers.get("push").fail_token("dead")
    tell(user)
    assert NotificationDelivery.objects.get(channel=PUSH).status == "sent"
    pushed()
    tell(user)
    assert [call["tokens"] for call in pushed()] == [["alive"]]


def test_mob_t07_only_dead_tokens() -> None:
    user = person()
    phone(user, "dead")
    providers.get("push").fail_token("dead")
    tell(user)
    assert NotificationDelivery.objects.get(channel=PUSH).status == "skipped"


@pytest.mark.parametrize("status", [429, 500])
def test_mob_t08_service_trouble_is_retried(status: int) -> None:
    user = person()
    phone(user, "token-1")
    with mock.patch.object(FakePush, "send", side_effect=ProviderError(f"FCM answered {status}")):
        tell(user)
    assert NotificationDelivery.objects.get(channel=PUSH).attempts == services.MAX_ATTEMPTS
    assert Device.objects.get().revoked_at is None


@pytest.mark.parametrize(
    ("status", "details", "error"),
    [
        (404, [{"errorCode": "UNREGISTERED"}], UNREGISTERED),
        (400, [{"fieldViolations": [{"field": "message.token"}]}], UNREGISTERED),
        (400, [{"fieldViolations": [{"field": "message.data"}]}], REJECTED),
        (403, [], REJECTED),
    ],
)
def test_mob_t08_answers_of_fcm(status: int, details: list[Any], error: str) -> None:
    """Our own mistake in a message must not cost users their devices."""
    import httpx

    def answer(request: httpx.Request) -> httpx.Response:
        if b'"good"' in request.content:
            return httpx.Response(200, json={"name": "m-1"})
        return httpx.Response(status, json={"error": {"code": status, "details": details}})

    push = FcmPush()
    push._http = httpx.Client(transport=httpx.MockTransport(answer))
    with mock.patch.object(FcmPush, "_token", return_value="access"):
        results = push.send(["bad", "good"], "Title", "Body", {})
    assert [(r.token, r.message_id, r.error) for r in results] == [("bad", None, error), ("good", "m-1", None)]


def test_mob_t09_push_carries_link_and_notification() -> None:
    user = person()
    phone(user, "token-1")
    tell(user, "milestone.approved", path=f"/contracts/{ID}?tab=milestones", payload={"milestone_id": MID})
    [call] = pushed()
    assert call["data"] == {
        "path": f"/contracts/{ID}?tab=milestones",
        "type": "milestone.approved",
        "link": f"crowdraise://contracts/{ID}/milestones/{MID}",
        "notification_id": str(Notification.objects.get().pk),
    }


@pytest.mark.parametrize(
    ("path", "event_type", "link"),
    [
        (f"/deals/{ID}", "deal.message", f"deals/{ID}"),
        (f"/contracts/{ID}", "contract.signed", f"contracts/{ID}"),
        (f"/contracts/{ID}/draft", "contract.draft_ready", f"contracts/{ID}"),
        (f"/contracts/{ID}#payments", "phase.overdue", f"contracts/{ID}?tab=payments"),
        (f"/contracts/{ID}", "payment.returned", f"contracts/{ID}?tab=payments"),
        (f"/contracts/{ID}?tab=milestones", "milestone.due", f"contracts/{ID}/milestones/{MID}"),
        (f"/contracts/{ID}", "release.completed", f"contracts/{ID}/milestones/{MID}"),
        (f"/disputes/{ID}", "dispute.raised", f"disputes/{ID}"),
        ("/onboarding/status", "verification.approved", "onboarding"),
        ("/account-status", "account.suspended", "onboarding"),
        ("/settings/payouts", "payout_account.changed", "settings"),
        (f"/startups/{ID}/documents", "artifact.ready", "notifications"),
        (f"/admin/contracts/{ID}", "payment.returned", "notifications"),
        (f"/distributions/{ID}", "distribution.completed", "notifications"),
        (f"/marketplace/purchases/{ID}", "run.completed", "notifications"),
        ("/contracts/not-an-id", "contract.signed", "notifications"),
        (f"/contracts/{ID}x", "contract.signed", "notifications"),
        ("", "deal.message", "notifications"),
    ],
)
def test_mob_t09_links(path: str, event_type: str, link: str) -> None:
    assert event_type in CATALOG
    assert to_app_link(path, event_type, {"milestone_id": MID}) == f"crowdraise://{link}"
    assert to_app_link(path, event_type, {"milestone_id": "x"}).count("milestones") == 0


# --- A signed-out phone gets nothing ------------------------------------------------------------------------------


def _reset_password(client: Any, user: User) -> None:
    sessions.revoke_all(user, "password_changed")


def _suspend(client: Any, user: User) -> None:
    boss = User.objects.create_user("boss@example.com", role=Role.ADMIN)
    deactivation.suspend(boss, user.pk, "Broke the rules of the platform.")


@pytest.mark.parametrize(
    "end",
    [
        lambda client, user: client.post(url("logout-all")),
        _reset_password,
        _suspend,
        lambda client, user: sessions.revoke_session(user, Device.objects.get().session_id),
    ],
    ids=["log-out-everywhere", "new-password", "suspended", "session-ended-from-another-device"],
)
def test_mob_t10_ended_session_ends_pushes(end: Any) -> None:
    user = person()
    client = phone(user, "token-1")
    assert devices.push_tokens(user.pk) == ["token-1"]
    end(client, user)
    assert devices.push_tokens(user.pk) == []


def test_mob_t10_own_password_change_keeps_this_phone() -> None:
    """The session that changed the password goes on, so its phone does too; the others stop."""
    user = person()
    mine = phone(user, "mine")
    phone(user, "other")
    body = {"current_password": PASSWORD, "new_password": "another long passphrase 42"}
    assert mine.post(url("password/change"), body, format="json").status_code < 300
    assert devices.push_tokens(user.pk) == ["mine"]


def test_mob_t10_refreshed_session_keeps_its_phone() -> None:
    user = person()
    client, body = signed_in(user.email, PASSWORD, "mobile")
    register(client, "token-1")
    answer = make_api("mobile").post(url("token/refresh"), {"refresh_token": body["refresh_token"]}, format="json")
    assert answer.status_code == 200
    assert devices.push_tokens(user.pk) == ["token-1"]


@pytest.mark.parametrize(
    ("event", "channel"),
    [
        ("deal.message", "messages"),
        ("phase.overdue", "money"),
        ("release.completed", "money"),
        ("contract.signed", "contracts"),
        ("milestone.submitted", "contracts"),
        ("verification.approved", "general"),
        ("", "general"),
    ],
)
def test_push_names_the_android_channel(event: str, channel: str) -> None:
    import httpx

    push, sent = FcmPush(), mock.Mock(return_value=httpx.Response(200, json={"name": "m"}))
    with mock.patch.object(FcmPush, "_token", return_value="access"), mock.patch.object(push._http, "post", sent):
        push.send(["t"], "Title", "Body", {"type": event})
    assert sent.call_args.kwargs["json"]["message"]["android"] == {"notification": {"channel_id": channel}}
