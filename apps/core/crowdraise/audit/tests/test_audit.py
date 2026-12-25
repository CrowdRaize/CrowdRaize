"""PLAT-F06 tests: hash chain, immutability, PII guard, verification, endpoints."""

import json
import runpy
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import Error, connection, transaction
from rest_framework.test import APIClient

from crowdraise.accounts.models import User
from crowdraise.audit import services
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.audit.tasks import verify_chain_daily
from crowdraise.auth.tests.factories import force_mfa
from crowdraise.platform.canonical import canonical_json

pytestmark = pytest.mark.django_db
GENESIS = "0" * 64


def add(n: int = 1, action: str = "thing.done", **kwargs: Any) -> list[AuditLog]:
    return [
        services.record(actor=None, action=action, target_type="thing", target_id=i, data={"n": i}, **kwargs)
        for i in range(n)
    ]


@contextmanager
def triggers_off() -> Iterator[None]:
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE audit_auditlog DISABLE TRIGGER USER")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE audit_auditlog ENABLE TRIGGER USER")


def test_plat_f06_t01_first_entry() -> None:
    row = add()[0]
    assert row.seq == 1
    assert row.prev_hash == GENESIS
    stored = AuditLog.objects.get(seq=1)
    assert stored.hash == services.compute_hash(GENESIS, services._entry(stored))
    assert len(stored.hash) == 64 and stored.actor_role == "system" and stored.actor_id is None


def test_plat_f06_hash_is_hmac_of_prev_and_canonical_entry() -> None:
    import hashlib
    import hmac

    from django.conf import settings

    row = add()[0]
    entry = {
        "seq": 1,
        "ts": row.ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "actor_id": None,
        "actor_role": "system",
        "action": "thing.done",
        "target_type": "thing",
        "target_id": "0",
        "data": {"n": 0},
    }
    expected = hmac.new(settings.AUDIT_HMAC_KEY, GENESIS.encode() + canonical_json(entry).encode(), hashlib.sha256)
    assert row.hash == expected.hexdigest()


def test_plat_f06_t02_chain_links() -> None:
    rows = add(3)
    assert [r.seq for r in rows] == [1, 2, 3]
    assert rows[1].prev_hash == rows[0].hash and rows[2].prev_hash == rows[1].hash


def test_plat_f06_t03_verify_clean() -> None:
    add(50)
    result = services.verify()
    assert (result.valid, result.checked, result.first_invalid_seq) == (True, 50, None)


def test_plat_f06_verify_empty_table() -> None:
    assert services.verify() == services.VerifyResult(True, 0, None)


def test_plat_f06_t04_tamper_detected() -> None:
    add(50)
    with triggers_off(), connection.cursor() as cursor:
        cursor.execute("""UPDATE audit_auditlog SET data = '{"n": 999}'::jsonb WHERE seq = 20""")
    result = services.verify()
    assert (result.valid, result.first_invalid_seq) == (False, 20)


def test_plat_f06_tampered_link_detected() -> None:
    add(10)
    with triggers_off(), connection.cursor() as cursor:
        cursor.execute("UPDATE audit_auditlog SET prev_hash = %s WHERE seq = 5", ["f" * 64])
    assert services.verify().first_invalid_seq == 5


def test_plat_f06_t05_deleted_row_detected() -> None:
    add(20)
    with triggers_off(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM audit_auditlog WHERE seq = 10")
    result = services.verify()
    assert (result.valid, result.first_invalid_seq) == (False, 11)


def test_plat_f06_t06_update_blocked() -> None:
    add(1)
    with pytest.raises(Error, match="audit log is append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE audit_auditlog SET action = 'x'")
    with pytest.raises(RuntimeError, match="append-only"):
        row = AuditLog.objects.get(seq=1)
        row.action = "x"
        row.save()
    with pytest.raises(Error, match="audit log is append-only"), transaction.atomic():
        AuditLog.objects.update(action="x")  # the queryset path skips Python overrides; the trigger still stops it


def test_plat_f06_t07_delete_and_truncate_blocked() -> None:
    add(1)
    with pytest.raises(Error, match="audit log is append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM audit_auditlog")
    with pytest.raises(Error, match="audit log is append-only"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("TRUNCATE audit_auditlog")
    with pytest.raises(RuntimeError, match="append-only"):
        AuditLog.objects.get(seq=1).delete()
    assert AuditLog.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_plat_f06_t08_gapless_under_concurrency() -> None:
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            for i in range(20):
                services.record(actor=None, action="load.test", target_type="thread", target_id=index, data={"i": i})
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    assert list(AuditLog.objects.values_list("seq", flat=True)) == list(range(1, 201))
    assert services.verify() == services.VerifyResult(True, 200, None)


def test_plat_f06_t09_rollback_leaves_no_gap() -> None:
    add(2)

    class Boom(Exception):
        pass

    with pytest.raises(Boom), transaction.atomic():
        assert add()[0].seq == 3
        raise Boom
    assert add()[0].seq == 3
    assert services.verify().valid


def test_plat_f06_t10_redaction() -> None:
    row = services.record(
        actor=None,
        action="a.b",
        target_type="t",
        target_id="1",
        data={"token": "abc", "n": 1, "nested": {"password": "p"}},
    )
    assert row.data == {"token": "[REDACTED]", "n": 1, "nested": {"password": "[REDACTED]"}}


def test_plat_f06_t11_pii_guard_by_key() -> None:
    with pytest.raises(ValueError, match=r"personal data at email$"):
        services.record(actor=None, action="a.b", target_type="t", target_id="1", data={"email": "a@b.com"})
    with pytest.raises(ValueError, match=r"personal data at after\.items\[1\]\.Full_Name"):
        services.record(
            actor=None, action="a.b", target_type="t", target_id="1", after={"items": [{}, {"Full_Name": "x"}]}
        )
    assert AuditLog.objects.count() == 0


@pytest.mark.parametrize("key", ["name", "phone", "address", "iban", "routing_number", "account_number", "tin"])
def test_plat_f06_pii_guard_all_keys(key: str) -> None:
    with pytest.raises(ValueError, match="personal data"):
        assert_no_pii({key: "x"})


def test_plat_f06_t12_pii_guard_by_value() -> None:
    with pytest.raises(ValueError, match="personal data at note"):
        services.record(actor=None, action="a.b", target_type="t", target_id="1", data={"note": "contact a@b.com"})
    assert_no_pii({"note": "price is 5 @ 3", "ids": [str(uuid.uuid4())], "n": 3})  # no error


def test_plat_f06_t13_before_after_reason() -> None:
    row = services.record(
        actor=None,
        action="a.b",
        target_type="t",
        target_id="1",
        before={"status": "a"},
        after={"status": "b"},
        reason="r",
    )
    assert row.data == {"before": {"status": "a"}, "after": {"status": "b"}, "reason": "r"}
    stored = AuditLog.objects.get(seq=row.seq)
    assert stored.hash == services.compute_hash(GENESIS, services._entry(stored))
    with triggers_off(), connection.cursor() as cursor:
        cursor.execute("""UPDATE audit_auditlog SET data = jsonb_set(data, '{reason}', '"other"')""")
    assert services.verify().first_invalid_seq == 1


def test_plat_f06_actor_roles(founder: User) -> None:
    system = services.record(actor=None, action="a.b", target_type="t", target_id=1)
    service = services.record(actor="service:ai", action="a.b", target_type="t", target_id=1)
    user = services.record(actor=founder, action="a.b", target_type="t", target_id=1)
    assert (system.actor_role, system.actor_id) == ("system", None)
    assert (service.actor_role, service.actor_id, service.data) == ("service", None, {"service": "ai"})
    assert (user.actor_role, user.actor_id) == ("founder", founder.pk)
    with pytest.raises(ValueError):
        services.record(actor="nonsense", action="a.b", target_type="t", target_id=1)


def test_plat_f06_role_resolver_hook(founder: User) -> None:
    previous = services._role_resolver  # AUTH registers its own at startup (AUTH-F10); put it back afterwards
    services.register_role_resolver(lambda user: "super_admin")
    try:
        assert services.record(actor=founder, action="a.b", target_type="t", target_id=1).actor_role == "super_admin"
    finally:
        services.register_role_resolver(previous)


def test_plat_f06_field_limits() -> None:
    for kwargs in ({"action": "x" * 101}, {"target_type": "x" * 65}, {"target_id": "x" * 65}, {"action": ""}):
        base: dict[str, Any] = {"actor": None, "action": "a.b", "target_type": "t", "target_id": "1"}
        with pytest.raises(ValueError):
            services.record(**{**base, **kwargs})


def test_plat_f06_non_json_values_are_normalised() -> None:
    row = services.record(actor=None, action="a.b", target_type="t", target_id=1, data={"id": uuid.UUID(int=5)})
    assert row.data == {"id": str(uuid.UUID(int=5))}
    assert services.verify().valid


def test_plat_f06_t19_partial_verify() -> None:
    add(50)
    assert services.verify(from_seq=30) == services.VerifyResult(True, 21, None)
    assert services.verify(from_seq=10, to_seq=19) == services.VerifyResult(True, 10, None)
    assert services.verify(from_seq=99).valid is False  # no anchor row to start from


def test_plat_f06_daily_verification(json_logs: list[dict[str, Any]]) -> None:
    add(3)
    assert verify_chain_daily().valid
    assert any(line["event"] == "audit.chain_verified" for line in json_logs)
    with triggers_off(), connection.cursor() as cursor:
        cursor.execute("""UPDATE audit_auditlog SET data = '{}'::jsonb WHERE seq = 2""")
    assert not verify_chain_daily().valid
    failure = next(line for line in json_logs if line["event"] == "audit.chain_invalid")
    assert failure["level"] == "error" and failure["first_invalid_seq"] == 2


# --- endpoints ---


@pytest.fixture
def staff_client(staff: User) -> APIClient:
    client = APIClient()
    force_mfa(client, staff)
    return client


def test_plat_f06_t14_verify_endpoint(staff_client: APIClient, founder: User) -> None:
    add(4)
    response = staff_client.get("/api/v1/admin/audit/verify")
    assert response.status_code == 200
    assert response.json() == {"valid": True, "checked": 4, "first_invalid_seq": None}
    assert staff_client.get("/api/v1/admin/audit/verify?from_seq=3").json()["checked"] == 2
    bad = staff_client.get("/api/v1/admin/audit/verify?from_seq=0")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "validation_error"

    regular = APIClient()
    regular.force_authenticate(founder)
    denied = regular.get("/api/v1/admin/audit/verify")
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "forbidden_role"
    anonymous = APIClient().get("/api/v1/admin/audit/verify")
    assert anonymous.status_code == 401 and anonymous.json()["error"]["code"] == "unauthenticated"
    for url in ("/api/v1/admin/audit", "/api/v1/admin/audit/export"):
        assert APIClient().get(url).status_code == 401
        assert regular.get(url).status_code == 403


def test_plat_f06_t15_export(staff_client: APIClient, staff: User) -> None:
    add(8)
    response = staff_client.get("/api/v1/admin/audit/export?from_seq=1&to_seq=5")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/x-ndjson"
    lines = b"".join(response.streaming_content).decode().splitlines()  # type: ignore[attr-defined]
    rows = [json.loads(line) for line in lines]
    assert [r["seq"] for r in rows] == [1, 2, 3, 4, 5]
    assert set(rows[0]) == {
        "seq", "ts", "actor_id", "actor_role", "action", "target_type", "target_id", "data", "prev_hash", "hash"
    }  # fmt: skip
    assert rows[0]["ts"].endswith("Z") and rows[1]["prev_hash"] == rows[0]["hash"]
    exported = AuditLog.objects.get(action="audit.exported")
    assert exported.seq == 9 and exported.actor_id == staff.pk and exported.actor_role == "admin"
    assert exported.data == {"from_seq": 1, "to_seq": 5}
    assert exported.target_type == "audit" and exported.target_id == "1-5"
    assert services.verify().valid


def test_plat_f06_export_default_range_and_empty(staff_client: APIClient) -> None:
    empty = staff_client.get("/api/v1/admin/audit/export")
    assert empty.status_code == 200 and b"".join(empty.streaming_content) == b""  # type: ignore[attr-defined]
    add(3)
    everything = staff_client.get("/api/v1/admin/audit/export")
    assert len(b"".join(everything.streaming_content).splitlines()) == 4  # type: ignore[attr-defined]  # 3 + the first export


def test_plat_f06_t16_export_range_limit(staff_client: APIClient) -> None:
    too_big = staff_client.get("/api/v1/admin/audit/export?from_seq=1&to_seq=100001")
    assert too_big.status_code == 400 and too_big.json()["error"]["code"] == "range_too_large"
    assert AuditLog.objects.count() == 0  # a refused export is not recorded
    ok = staff_client.get("/api/v1/admin/audit/export?from_seq=1&to_seq=100000")
    assert ok.status_code == 200


def test_plat_f06_t17_list_filters(staff_client: APIClient, founder: User) -> None:
    services.record(actor=None, action="x.one", target_type="contract", target_id="c1")
    services.record(actor=founder, action="y.two", target_type="deal", target_id="d1")
    services.record(actor=None, action="x.one", target_type="contract", target_id="c2")
    everything = staff_client.get("/api/v1/admin/audit").json()
    assert set(everything) == {"results", "next_cursor"}
    assert [r["seq"] for r in everything["results"]] == [3, 2, 1]
    only_x = staff_client.get("/api/v1/admin/audit?action=x.one").json()
    assert [r["target_id"] for r in only_x["results"]] == ["c2", "c1"]
    assert [r["seq"] for r in staff_client.get("/api/v1/admin/audit?target_type=deal").json()["results"]] == [2]
    assert [r["seq"] for r in staff_client.get("/api/v1/admin/audit?target_id=c1").json()["results"]] == [1]
    assert [r["seq"] for r in staff_client.get(f"/api/v1/admin/audit?actor_id={founder.pk}").json()["results"]] == [2]
    assert staff_client.get("/api/v1/admin/audit?actor_id=nope").status_code == 400
    future = staff_client.get("/api/v1/admin/audit?from=2999-01-01T00:00:00Z").json()
    assert future["results"] == []
    past = staff_client.get("/api/v1/admin/audit?to=2000-01-01T00:00:00Z").json()
    assert past["results"] == []
    page = staff_client.get("/api/v1/admin/audit?limit=2").json()
    assert len(page["results"]) == 2 and page["next_cursor"]
    rest = staff_client.get("/api/v1/admin/audit", {"limit": 2, "cursor": page["next_cursor"]}).json()
    assert [r["seq"] for r in rest["results"]] == [1] and rest["next_cursor"] is None


def test_plat_f06_no_write_endpoints(staff_client: APIClient) -> None:
    add(1)
    for method in (staff_client.post, staff_client.put, staff_client.patch, staff_client.delete):
        assert method("/api/v1/admin/audit").status_code == 405
        assert method("/api/v1/admin/audit/1").status_code == 404


@pytest.mark.filterwarnings("ignore:.*found in sys.modules:RuntimeWarning")
def test_plat_f06_t18_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AUDIT_HMAC_KEY")
    with pytest.raises(ImproperlyConfigured, match="AUDIT_HMAC_KEY"):
        runpy.run_module("config.settings")
    monkeypatch.setenv("AUDIT_HMAC_KEY", "not base64!!")
    with pytest.raises(ImproperlyConfigured, match="base64"):
        runpy.run_module("config.settings")
    monkeypatch.setenv("AUDIT_HMAC_KEY", "c2hvcnQ=")
    with pytest.raises(ImproperlyConfigured, match="32 bytes"):
        runpy.run_module("config.settings")


def test_plat_f06_admin_not_registered() -> None:
    from django.apps import apps

    assert not hasattr(apps.get_app_config("audit"), "admin_site")
    assert "django.contrib.admin" not in __import__("django.conf").conf.settings.INSTALLED_APPS
