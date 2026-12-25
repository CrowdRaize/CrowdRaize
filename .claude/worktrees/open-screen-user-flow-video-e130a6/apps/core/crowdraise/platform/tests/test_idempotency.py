"""PLAT-F05 tests: @idempotent, IdempotencyRecord, purge_idempotency."""

import io
import threading
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.core.management import call_command
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User
from crowdraise.platform.canonical import canonical_json
from crowdraise.platform.models import IdempotencyRecord
from crowdraise.platform.tests.urls import ChargeCounter

pytestmark = [pytest.mark.django_db, pytest.mark.urls("crowdraise.platform.tests.urls")]
URL = "/api/v1/test/charge"


@pytest.fixture(autouse=True)
def reset_counter() -> Iterator[None]:
    ChargeCounter.count, ChargeCounter.delay, ChargeCounter.mode = 0, 0.0, "ok"
    yield
    ChargeCounter.count, ChargeCounter.delay, ChargeCounter.mode = 0, 0.0, "ok"


def make_user(email: str) -> User:
    return User.objects.create_user(email, role=Role.FOUNDER)


@pytest.fixture
def user() -> User:
    return make_user("a@example.com")


@pytest.fixture
def api(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client


def post(client: APIClient, key: str | None = "k1", body: Any = None, url: str = URL) -> Any:
    extra: dict[str, Any] = {"HTTP_IDEMPOTENCY_KEY": key} if key is not None else {}
    return client.post(url, {"amount_minor": 1000} if body is None else body, format="json", **extra)


def test_plat_f05_t01_first_call(api: APIClient, user: User) -> None:
    response = post(api)
    assert response.status_code == 201
    assert response.json() == {"id": "c1", "amount_minor": 1000}
    assert ChargeCounter.count == 1
    record = IdempotencyRecord.objects.get()
    assert record.state == "completed"
    assert (record.scope, record.key, record.method, record.user_id) == (f"user:{user.pk}", "k1", "POST", user.pk)
    assert record.response_status == 201
    assert record.response_headers["Location"] == "/api/v1/test/charges/c1"
    assert record.response_headers["Content-Type"] == "application/json"
    assert len(record.request_hash) == 64
    assert timedelta(hours=23, minutes=59) < record.expires_at - timezone.now() <= timedelta(hours=24)


def test_plat_f05_t02_replay(api: APIClient) -> None:
    first = post(api)
    second = post(api)
    assert (second.status_code, second.json()) == (first.status_code, first.json())
    assert second["Idempotent-Replayed"] == "true"
    assert "Idempotent-Replayed" not in first
    assert second["Location"] == first["Location"]
    assert second["Content-Type"].startswith("application/json")
    assert ChargeCounter.count == 1


def test_plat_f05_t03_missing_key(api: APIClient) -> None:
    response = post(api, key=None)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "idempotency_key_required"
    assert ChargeCounter.count == 0
    assert IdempotencyRecord.objects.count() == 0


def test_plat_f05_t04_optional_endpoint(api: APIClient) -> None:
    response = post(api, key=None, url="/api/v1/test/charge-optional")
    assert (response.status_code, response.json()) == (201, {"n": 1})
    assert IdempotencyRecord.objects.count() == 0
    keyed = post(api, key="opt-1", url="/api/v1/test/charge-optional")
    again = post(api, key="opt-1", url="/api/v1/test/charge-optional")
    assert again["Idempotent-Replayed"] == "true" and again.json() == keyed.json()
    assert ChargeCounter.count == 2


@pytest.mark.parametrize("key", ["has space", "x" * 256, "bad/slash", "emoji-é"])
def test_plat_f05_t05_malformed_key(api: APIClient, key: str) -> None:
    response = post(api, key=key)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"]["Idempotency-Key"]
    assert ChargeCounter.count == 0


def test_plat_f05_key_length_boundaries(api: APIClient) -> None:
    assert post(api, key="x").status_code == 201
    assert post(api, key="y" * 255).status_code == 201
    assert post(api, key="a_b-c:d.e").status_code == 201


def test_plat_f05_t06_mismatch(api: APIClient) -> None:
    assert post(api, body={"amount_minor": 1}).status_code == 201
    response = post(api, body={"amount_minor": 2})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "idempotency_key_mismatch"
    assert ChargeCounter.count == 1


def test_plat_f05_mismatch_on_different_path(api: APIClient) -> None:
    assert post(api).status_code == 201
    other = post(api, url="/api/v1/test/charge-optional")
    assert other.status_code == 422


def test_plat_f05_t07_in_progress(api: APIClient, user: User) -> None:
    first = post(api)  # learn the hash a real request produces, then rewind the row to in_progress
    IdempotencyRecord.objects.update(state="in_progress", response_status=None, response_body=None)
    assert first.status_code == 201
    response = post(api)
    assert response.status_code == 409
    assert response["Retry-After"] == "1"
    assert response.json()["error"]["code"] == "idempotency_in_progress"
    assert ChargeCounter.count == 1


@pytest.mark.django_db(transaction=True)
def test_plat_f05_t08_concurrent_duplicates(user: User) -> None:
    ChargeCounter.delay = 0.3
    barrier = threading.Barrier(5)
    statuses: list[tuple[int, str | None]] = []
    lock = threading.Lock()

    def worker() -> None:
        client = APIClient()
        client.force_authenticate(user)
        try:
            barrier.wait(timeout=5)
            response = post(client, key="race")
            result = (response.status_code, response.headers.get("Idempotent-Replayed"))
        finally:
            connection.close()
        with lock:
            statuses.append(result)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert len(statuses) == 5
    assert ChargeCounter.count == 1
    assert statuses.count((201, None)) == 1
    assert all(s in {(201, None), (201, "true"), (409, None)} for s in statuses)
    assert IdempotencyRecord.objects.count() == 1
    assert post_replay(user).status_code == 201


def post_replay(user: User) -> Any:
    client = APIClient()
    client.force_authenticate(user)
    response = post(client, key="race")
    assert response["Idempotent-Replayed"] == "true"
    assert ChargeCounter.count == 1
    return response


def test_plat_f05_t09_4xx_stored(api: APIClient) -> None:
    ChargeCounter.mode = "domain_error"
    first = post(api)
    assert first.status_code == 400 and first.json()["error"]["code"] == "charge_declined"
    ChargeCounter.mode = "ok"
    second = post(api)
    assert second.status_code == 400
    assert second.json()["error"]["code"] == "charge_declined"
    assert second["Idempotent-Replayed"] == "true"
    assert ChargeCounter.count == 1
    assert IdempotencyRecord.objects.get().state == "completed"


def test_plat_f05_t10_5xx_not_stored(user: User) -> None:
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(user)
    ChargeCounter.mode = "boom"
    first = post(client)
    assert first.status_code == 500
    assert IdempotencyRecord.objects.count() == 0
    ChargeCounter.mode = "ok"
    retry = post(client)
    assert retry.status_code == 201
    assert "Idempotent-Replayed" not in retry
    assert ChargeCounter.count == 2


def test_plat_f05_t11_per_user_scope(api: APIClient) -> None:
    other = APIClient()
    other.force_authenticate(make_user("b@example.com"))
    assert post(api).status_code == 201
    assert post(other).status_code == 201
    assert ChargeCounter.count == 2
    assert IdempotencyRecord.objects.count() == 2
    assert {r.scope.split(":")[0] for r in IdempotencyRecord.objects.all()} == {"user"}


def test_plat_f05_anonymous_scoped_by_ip() -> None:
    client = APIClient()
    assert post(client).status_code == 201
    assert post(client)["Idempotent-Replayed"] == "true"
    record = IdempotencyRecord.objects.get()
    assert record.user_id is None
    assert record.scope == "ip:127.0.0.1"
    other_ip = post_from(client, "10.1.2.3")
    assert other_ip.status_code == 201
    assert IdempotencyRecord.objects.count() == 2


def post_from(client: APIClient, addr: str) -> Any:
    return client.post(URL, {"amount_minor": 1000}, format="json", HTTP_IDEMPOTENCY_KEY="k1", REMOTE_ADDR=addr)


def test_plat_f05_t12_expiry(api: APIClient) -> None:
    assert post(api).status_code == 201
    with time_machine.travel(timezone.now() + timedelta(hours=25), tick=True):
        again = post(api)
    assert again.status_code == 201
    assert "Idempotent-Replayed" not in again
    assert ChargeCounter.count == 2
    assert IdempotencyRecord.objects.count() == 1
    assert IdempotencyRecord.objects.get().expires_at > timezone.now() + timedelta(hours=23)


def test_plat_f05_not_expired_inside_window(api: APIClient) -> None:
    assert post(api).status_code == 201
    with time_machine.travel(timezone.now() + timedelta(hours=23), tick=True):
        assert post(api)["Idempotent-Replayed"] == "true"


def test_plat_f05_t13_key_order_irrelevant(api: APIClient) -> None:
    assert canonical_json({"a": 1, "b": 2}) == canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'
    assert post(api, body={"a": 1, "b": 2}).status_code == 201
    replay = api.post(URL, '{"b": 2,   "a": 1}', content_type="application/json", HTTP_IDEMPOTENCY_KEY="k1")
    assert replay.status_code == 201
    assert replay["Idempotent-Replayed"] == "true"
    assert ChargeCounter.count == 1


def test_plat_f05_multipart_hash_covers_files(api: APIClient) -> None:
    def upload(content: bytes) -> Any:
        file = io.BytesIO(content)
        file.name = "a.txt"
        return api.post(
            "/api/v1/test/charge-optional", {"note": "x", "file": file}, format="multipart", HTTP_IDEMPOTENCY_KEY="mp"
        )

    assert upload(b"one").status_code == 201
    assert upload(b"one")["Idempotent-Replayed"] == "true"
    assert upload(b"two").status_code == 422


def test_plat_f05_t14_purge_command(api: APIClient) -> None:
    for i in range(3):
        post(api, key=f"p{i}")
    now = timezone.now()
    IdempotencyRecord.objects.filter(key__in=["p0", "p1"]).update(expires_at=now - timedelta(minutes=1))
    out = io.StringIO()
    call_command("purge_idempotency", stdout=out)
    assert "Deleted 2" in out.getvalue()
    assert list(IdempotencyRecord.objects.values_list("key", flat=True)) == ["p2"]


def test_plat_f05_t15_schema() -> None:
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)  # type: ignore[no-untyped-call]
    by_name = {p["name"]: p for p in schema["paths"]["/api/v1/test/charge"]["post"]["parameters"]}
    assert by_name["Idempotency-Key"]["in"] == "header"
    assert by_name["Idempotency-Key"]["required"] is True
    optional = {p["name"]: p for p in schema["paths"]["/api/v1/test/charge-optional"]["post"]["parameters"]}
    assert optional["Idempotency-Key"].get("required", False) is False


def test_plat_f05_unique_scope_key_constraint(user: User) -> None:
    from django.db import IntegrityError, transaction

    def row() -> IdempotencyRecord:
        return IdempotencyRecord(
            scope="ip:1.1.1.1", key="dup", method="POST", path="/", request_hash="0" * 64, expires_at=timezone.now()
        )

    row().save()
    with pytest.raises(IntegrityError), transaction.atomic():
        row().save()
