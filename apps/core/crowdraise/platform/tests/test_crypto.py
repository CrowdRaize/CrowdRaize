"""PLAT-F11 tests: AES-256-GCM helper, key ring, encrypted fields, rotation command."""

import base64
import json
import re
import time
from collections.abc import Callable
from io import StringIO
from typing import Any

import pytest
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.core.management import CommandError, call_command
from django.db import connection

from crowdraise.platform import crypto
from crowdraise.platform.crypto import DecryptionError
from crowdraise.platform.tests.testapp.models import Secret

KEY_A = base64.b64encode(b"A" * 32).decode()
KEY_B = base64.b64encode(b"B" * 32).decode()
SSN = "123-45-6789"


def use_keys(settings: Any, keys: dict[str, str], active: str) -> None:
    settings.ENCRYPTION_KEYS, settings.ENCRYPTION_ACTIVE_KID = crypto.load_keyring(json.dumps(keys), active)


@pytest.fixture(autouse=True)
def ring_a(settings: Any) -> None:
    use_keys(settings, {"a": KEY_A}, "a")


def tamper(token: str, index: int) -> str:
    parts = token.split(":")
    chars = list(parts[index])
    chars[0] = "A" if chars[0] != "A" else "B"
    parts[index] = "".join(chars)
    return ":".join(parts)


def test_plat_f11_t01_round_trip() -> None:
    assert crypto.decrypt(crypto.encrypt(b"hello")) == b"hello"
    assert crypto.decrypt_str(crypto.encrypt_str("héllo ✓")) == "héllo ✓"
    assert crypto.decrypt(crypto.encrypt(b"")) == b""


def test_plat_f11_t02_format() -> None:
    token = crypto.encrypt(b"x")
    assert re.fullmatch(r"v1:[a-z0-9]{1,16}:[A-Za-z0-9_-]+:[A-Za-z0-9_-]+", token)
    assert token.startswith("v1:a:") and crypto.is_encrypted(token)
    assert not crypto.is_encrypted("plain text") and not crypto.is_encrypted("v1:a:b")


def test_plat_f11_t03_nonce_uniqueness() -> None:
    tokens = {crypto.encrypt(b"same") for _ in range(500)}
    assert len(tokens) == 500
    assert len({t.split(":")[2] for t in tokens}) == 500


@pytest.mark.parametrize("index", [2, 3])
def test_plat_f11_t04_tamper(index: int) -> None:
    with pytest.raises(DecryptionError, match="integrity check failed"):
        crypto.decrypt(tamper(crypto.encrypt(b"secret"), index))


def test_plat_f11_t05_wrong_aad() -> None:
    token = crypto.encrypt(b"secret", aad=b"A")
    assert crypto.decrypt(token, aad=b"A") == b"secret"
    with pytest.raises(DecryptionError, match="integrity check failed"):
        crypto.decrypt(token, aad=b"B")
    with pytest.raises(DecryptionError):
        crypto.decrypt(token)


def test_plat_f11_t06_unknown_kid_and_format_errors() -> None:
    token = crypto.encrypt(b"x")
    with pytest.raises(DecryptionError, match="unknown key id"):
        crypto.decrypt(token.replace("v1:a:", "v1:zz:", 1))
    with pytest.raises(DecryptionError, match="unsupported version"):
        crypto.decrypt(token.replace("v1:", "v2:", 1))
    for bad in ("", "v1:a:b", "v1:a:b:c:d", "v1:a:!!!:!!!", "v1:a:AAAA:AAAA"):
        with pytest.raises(DecryptionError, match="malformed token"):
            crypto.decrypt(bad)


def test_plat_f11_t07_rotation_read(settings: Any) -> None:
    old = crypto.encrypt(b"old value")
    use_keys(settings, {"a": KEY_A, "b": KEY_B}, "b")
    assert crypto.decrypt(old) == b"old value"
    assert crypto.encrypt(b"new").startswith("v1:b:")
    use_keys(settings, {"b": KEY_B}, "b")  # key a dropped: old values no longer readable
    with pytest.raises(DecryptionError, match="unknown key id"):
        crypto.decrypt(old)


def test_plat_f11_t08_rotate(settings: Any) -> None:
    old = crypto.encrypt(b"payload", aad=b"ctx")
    use_keys(settings, {"a": KEY_A, "b": KEY_B}, "b")
    new = crypto.rotate(old, aad=b"ctx")
    assert new.startswith("v1:b:") and crypto.decrypt(new, aad=b"ctx") == b"payload"
    assert crypto.rotate(new, aad=b"ctx") == new  # already active: unchanged


@pytest.mark.django_db
def test_plat_f11_t09_field_round_trip() -> None:
    secret = Secret.objects.create(ssn=SSN)
    assert Secret.objects.get(pk=secret.pk).ssn == SSN
    with connection.cursor() as cursor:
        cursor.execute("SELECT ssn FROM platform_testapp_secret WHERE id = %s", [secret.pk])
        raw = cursor.fetchone()[0]
    assert raw.startswith("v1:a:") and SSN not in raw
    secret.ssn = None
    secret.save()
    assert Secret.objects.get(pk=secret.pk).ssn is None


@pytest.mark.django_db
def test_plat_f11_t10_column_binding() -> None:
    secret = Secret.objects.create(ssn=SSN, other="x")
    with connection.cursor() as cursor:
        cursor.execute("UPDATE platform_testapp_secret SET other = ssn WHERE id = %s", [secret.pk])
    with pytest.raises(DecryptionError, match="integrity check failed"):
        Secret.objects.get(pk=secret.pk)


@pytest.mark.django_db
def test_plat_f11_t11_lookups_blocked() -> None:
    Secret.objects.create(ssn=SSN)
    for lookup in ({"ssn": SSN}, {"ssn__exact": SSN}, {"ssn__contains": "123"}, {"ssn__iexact": "x"}):
        with pytest.raises(FieldError, match="cannot be queried"):
            list(Secret.objects.filter(**lookup))
    assert Secret.objects.filter(ssn__isnull=True).count() == 0
    assert Secret.objects.filter(ssn__isnull=False).count() == 1


@pytest.mark.django_db
def test_plat_f11_t12_json_field() -> None:
    payload = {"a": 1, "nested": {"list": [1, "two", None], "ok": True}}
    secret = Secret.objects.create(data=payload)  # type: ignore[misc]
    assert Secret.objects.get(pk=secret.pk).data == payload
    with connection.cursor() as cursor:
        cursor.execute("SELECT data FROM platform_testapp_secret WHERE id = %s", [secret.pk])
        assert "nested" not in cursor.fetchone()[0]
    for value in ([1, 2], "text", 5, False):
        secret.data = value
        secret.save()
        assert Secret.objects.get(pk=secret.pk).data == value


@pytest.mark.django_db
def test_plat_f11_t13_rotate_command(settings: Any) -> None:
    secrets = [Secret.objects.create(ssn=f"ssn-{i}", data={"i": i}) for i in range(3)]  # type: ignore[misc]
    Secret.objects.create(ssn=None)  # null column: untouched
    use_keys(settings, {"a": KEY_A, "b": KEY_B}, "b")
    other = Secret.objects.create(ssn="already-new")  # written with b
    out = StringIO()
    call_command("rotate_encryption", model="platform_testapp.Secret", field="ssn", batch=2, stdout=out)
    assert "Rotated 3 value(s); 0 failed." in out.getvalue()
    call_command("rotate_encryption", model="platform_testapp.Secret", field="data", stdout=StringIO())
    with connection.cursor() as cursor:
        cursor.execute("SELECT ssn, data FROM platform_testapp_secret WHERE ssn IS NOT NULL")
        rows = cursor.fetchall()
    assert len(rows) == 4 and all(r[0].startswith("v1:b:") for r in rows)
    use_keys(settings, {"b": KEY_B}, "b")  # key a gone: everything must still read
    assert [Secret.objects.get(pk=s.pk).ssn for s in secrets] == ["ssn-0", "ssn-1", "ssn-2"]
    assert [Secret.objects.get(pk=s.pk).data for s in secrets] == [{"i": 0}, {"i": 1}, {"i": 2}]
    assert Secret.objects.get(pk=other.pk).ssn == "already-new"
    out = StringIO()
    call_command("rotate_encryption", model="platform_testapp.Secret", field="ssn", stdout=out)
    assert "Rotated 0 value(s)" in out.getvalue()  # idempotent


@pytest.mark.django_db
def test_plat_f11_rotate_command_reports_failures(settings: Any) -> None:
    Secret.objects.create(ssn="x")
    use_keys(settings, {"b": KEY_B}, "b")  # the key that wrote the row is gone
    with pytest.raises(CommandError, match="could not be decrypted"):
        call_command("rotate_encryption", model="platform_testapp.Secret", field="ssn", stdout=StringIO())
    with pytest.raises(CommandError, match="not an encrypted field"):
        call_command("rotate_encryption", model="platform_testapp.Secret", field="created_at", stdout=StringIO())
    with pytest.raises(CommandError, match="Unknown model"):
        call_command("rotate_encryption", model="nope.Nothing", field="x", stdout=StringIO())


def test_plat_f11_t14_bad_config() -> None:
    sixteen = base64.b64encode(b"A" * 16).decode()
    cases: list[tuple[str, str, str]] = [
        (json.dumps({"a": sixteen}), "a", "exactly 32 bytes"),
        (json.dumps({"a": KEY_A}), "missing", "ENCRYPTION_ACTIVE_KID"),
        ("not json", "a", "JSON object"),
        ("[]", "a", "JSON object"),
        ("{}", "a", "JSON object"),
        (json.dumps({"BAD KID": KEY_A}), "a", "key ids"),
        (json.dumps({"a": "***not base64***"}), "a", "base64"),
        (json.dumps({"a": 5}), "a", "exactly 32 bytes"),
    ]
    for raw, active, expected in cases:
        with pytest.raises(ImproperlyConfigured, match=expected) as caught:
            crypto.load_keyring(raw, active)
        assert KEY_A not in str(caught.value) and sixteen not in str(caught.value)
    keys, active = crypto.load_keyring(json.dumps({"a": KEY_A, "b2": KEY_B}), "b2")
    assert set(keys) == {"a", "b2"} and active == "b2"


def test_plat_f11_t15_error_messages_are_safe(settings: Any) -> None:
    secret_text = "top-secret-plaintext"
    token = crypto.encrypt_str(secret_text, aad=b"ctx")
    use_keys(settings, {"b": KEY_B}, "b")
    attempts: list[Callable[[], object]] = [
        lambda: crypto.decrypt(token, aad=b"ctx"),  # unknown kid
        lambda: crypto.decrypt(token.replace("v1:", "v9:", 1)),
        lambda: crypto.decrypt("garbage"),
        lambda: crypto.decrypt(tamper(crypto.encrypt_str(secret_text), 3)),
    ]
    for attempt in attempts:
        with pytest.raises(DecryptionError) as caught:
            attempt()
        message = str(caught.value)
        for sensitive in (KEY_A, KEY_B, secret_text, "AAAAAAAA", "BBBBBBBB"):
            assert sensitive not in message


def test_plat_f11_performance_1kb() -> None:
    data = b"x" * 1024
    start = time.perf_counter()
    for _ in range(200):
        crypto.decrypt(crypto.encrypt(data))
    per_pair_ms = (time.perf_counter() - start) / 200 * 1000
    assert per_pair_ms < 2  # encrypt + decrypt together, so each is well under 1 ms
