"""PLAT-F04 tests: BaseModel, VersionedModel, cursor pagination, money helpers."""

import threading
import uuid
from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client
from hypothesis import given
from hypothesis import strategies as st

from crowdraise.platform import money
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import VersionConflict
from crowdraise.platform.tests.testapp.models import Note, Payment, Widget

TEST_URLS = "crowdraise.platform.tests.urls"


# --- BaseModel / VersionedModel ---


@pytest.mark.django_db
def test_plat_f04_t01_uuid_and_timestamps() -> None:
    note = Note.objects.create(text="hello")
    assert isinstance(note.id, uuid.UUID)
    assert note.id.version == 4
    assert note.created_at is not None
    assert note.updated_at is not None
    assert Note._meta.ordering == ("-created_at", "-id")


@pytest.mark.django_db
def test_plat_f04_t04_version_happy_path() -> None:
    widget = Widget.objects.create(name="a")
    assert widget.version == 1
    widget.name = "b"
    widget.save_with_version(1)
    assert widget.version == 2
    stored = Widget.objects.get(pk=widget.pk)
    assert (stored.name, stored.version) == ("b", 2)


@pytest.mark.django_db
def test_plat_f04_t05_version_conflict() -> None:
    widget = Widget.objects.create(name="a")
    first = Widget.objects.get(pk=widget.pk)
    second = Widget.objects.get(pk=widget.pk)
    first.name = "first"
    first.save_with_version(1)
    second.name = "second"
    with pytest.raises(VersionConflict) as excinfo:
        second.save_with_version(1)
    assert excinfo.value.code == "version_conflict"
    assert excinfo.value.status == 409
    assert excinfo.value.details == {"current_version": 2}
    assert second.version == 1
    assert Widget.objects.get(pk=widget.pk).name == "first"


@pytest.mark.django_db
@pytest.mark.urls(TEST_URLS)
def test_plat_f04_t05_version_conflict_through_api(client: Client) -> None:
    widget = Widget.objects.create(name="a")
    url = f"/api/v1/test/widgets/{widget.id}"
    ok = client.patch(url, {"name": "b", "version": 1}, content_type="application/json")
    assert ok.status_code == 200
    assert ok.json()["version"] == 2
    stale = client.patch(url, {"name": "c", "version": 1}, content_type="application/json")
    assert stale.status_code == 409
    error = stale.json()["error"]
    assert error["code"] == "version_conflict"
    assert error["message"] == "This record was changed by someone else. Reload and try again."
    assert error["details"] == {"current_version": 2}


@pytest.mark.django_db
def test_plat_f04_update_fields_limits_columns() -> None:
    widget = Widget.objects.create(name="a", quantity=1)
    stale_copy = Widget.objects.get(pk=widget.pk)
    Widget.objects.filter(pk=widget.pk).update(quantity=5)  # changed without a version bump
    stale_copy.name = "b"
    stale_copy.save_with_version(1, update_fields=["name"])
    stored = Widget.objects.get(pk=widget.pk)
    assert (stored.name, stored.quantity, stored.version) == ("b", 5, 2)
    with pytest.raises(ValueError, match="Unknown fields"):
        stale_copy.save_with_version(2, update_fields=["nope"])


@pytest.mark.django_db
def test_plat_f04_version_conflict_on_deleted_row() -> None:
    widget = Widget.objects.create(name="a")
    Widget.objects.filter(pk=widget.pk).delete()
    with pytest.raises(VersionConflict) as excinfo:
        widget.save_with_version(1)
    assert excinfo.value.details == {"current_version": None}


@pytest.mark.django_db(transaction=True)
def test_plat_f04_t06_concurrent_version_saves() -> None:
    widget = Widget.objects.create(name="start")
    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(name: str) -> None:
        try:
            mine = Widget.objects.get(pk=widget.pk)
            mine.name = name
            barrier.wait(timeout=5)
            with transaction.atomic():
                mine.save_with_version(1)
            result = "ok"
        except VersionConflict:
            result = "conflict"
        finally:
            connection.close()
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=worker, args=(f"writer-{i}",)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(outcomes) == ["conflict", "ok"]
    assert Widget.objects.get(pk=widget.pk).version == 2


# --- Pagination ---


@pytest.mark.django_db
@pytest.mark.urls(TEST_URLS)
def test_plat_f04_t07_pagination_shape(client: Client) -> None:
    created = [Note.objects.create(text=f"n{i}") for i in range(25)]
    expected_order = [str(n.id) for n in sorted(created, key=lambda n: (n.created_at, n.id), reverse=True)]

    seen: list[str] = []
    page_sizes: list[int] = []
    cursor: str | None = None
    for _ in range(5):
        params: dict[str, Any] = {"limit": 10}
        if cursor:
            params["cursor"] = cursor
        response = client.get("/api/v1/test/notes", params)
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"results", "next_cursor"}
        page_sizes.append(len(body["results"]))
        seen.extend(row["id"] for row in body["results"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
        assert isinstance(cursor, str)
        assert "http" not in cursor
    assert page_sizes == [10, 10, 5]
    assert cursor is None
    assert len(seen) == len(set(seen)) == 25
    assert seen == expected_order


@pytest.mark.django_db
@pytest.mark.urls(TEST_URLS)
def test_plat_f04_pagination_default_limit(client: Client) -> None:
    for i in range(21):
        Note.objects.create(text=str(i))
    body = client.get("/api/v1/test/notes").json()
    assert len(body["results"]) == 20
    assert body["next_cursor"] is not None


@pytest.mark.django_db
@pytest.mark.urls(TEST_URLS)
@pytest.mark.parametrize("limit", ["0", "101", "-1", "abc"])
def test_plat_f04_t08_pagination_limits(client: Client, limit: str) -> None:
    response = client.get("/api/v1/test/notes", {"limit": limit})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert error["details"]["fields"]["limit"]


@pytest.mark.django_db
@pytest.mark.urls(TEST_URLS)
def test_plat_f04_t09_invalid_cursor(client: Client) -> None:
    response = client.get("/api/v1/test/notes", {"cursor": "garbage"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_cursor"


def test_plat_f04_pagination_is_default_and_documented(client: Client) -> None:
    from django.conf import settings

    assert settings.REST_FRAMEWORK["DEFAULT_PAGINATION_CLASS"] == "crowdraise.platform.pagination.CursorPagination"


# --- Money ---


def test_plat_f04_t10_currency_validation() -> None:
    assert money.validate_currency("usd") == "USD"
    for bad in ("XXX1", "ZZZ"):
        with pytest.raises(DomainError) as excinfo:
            money.validate_currency(bad)
        assert (excinfo.value.code, excinfo.value.status) == ("invalid_currency", 400)
        assert excinfo.value.details == {"currency": bad}


def test_plat_f04_minor_units_table() -> None:
    assert (money.minor_units("USD"), money.minor_units("JPY"), money.minor_units("KWD")) == (2, 0, 3)
    assert money.minor_units("eur") == 2
    assert all(len(code) == 3 and code.isupper() for code in money.CURRENCY_MINOR_UNITS)
    for not_money in ("XAU", "XXX", "XTS", "XDR"):
        assert not_money not in money.CURRENCY_MINOR_UNITS


def test_plat_f04_t11_to_minor_rounding_and_precision() -> None:
    with pytest.raises(DomainError) as excinfo:
        money.to_minor("10.005", "USD")
    assert (excinfo.value.code, excinfo.value.status) == ("invalid_amount", 400)
    assert money.to_minor("10.00", "USD") == 1000
    assert money.to_minor("5", "JPY") == 5
    assert money.to_minor(Decimal("10.000"), "USD") == 1000  # trailing zeros are not extra precision
    assert money.to_minor("-0.05", "USD") == -5
    assert money.to_minor("1.234", "KWD") == 1234
    for bad in ("abc", "NaN", "Infinity", ""):
        with pytest.raises(DomainError):
            money.to_minor(bad, "USD")
    with pytest.raises(DomainError):
        money.to_minor("5.5", "JPY")


def test_plat_f04_from_minor() -> None:
    assert money.from_minor(1000, "USD") == Decimal("10.00")
    assert str(money.from_minor(1000, "USD")) == "10.00"
    assert money.from_minor(5, "JPY") == Decimal(5)
    assert str(money.from_minor(1234, "KWD")) == "1.234"


def test_plat_f04_t12_float_rejected() -> None:
    with pytest.raises(TypeError):
        money.to_minor(1.5, "USD")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        money.percent_of(100, 1.0)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        money.percent_of(100.0, Decimal(1))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        money.from_minor(1.0, "USD")  # type: ignore[arg-type]


def _reference_percent_half_up(amount_minor: int, pct: Decimal) -> int:
    """Integer-only reference for amount * pct / 100 rounded half up (pct has at most 2 decimals, amount >= 0)."""
    hundredths = int(pct * 100)
    numerator = amount_minor * hundredths
    return (numerator + 5000) // 10000


@given(
    amount=st.integers(min_value=0, max_value=10**12),
    pct=st.decimals(min_value=0, max_value=100, places=2, allow_nan=False, allow_infinity=False),
)
def test_plat_f04_t13_percent_of_property(amount: int, pct: Decimal) -> None:
    assert money.percent_of(amount, pct) == _reference_percent_half_up(amount, pct)


def test_plat_f04_t13_percent_of_examples() -> None:
    assert money.percent_of(10_000_000, Decimal("1")) == 100_000
    assert money.percent_of(50, Decimal("1")) == 1  # 0.5 rounds half up
    assert money.percent_of(49, Decimal("1")) == 0
    assert money.percent_of(150, Decimal("1")) == 2  # 1.5 → 2


def test_plat_f04_t14_format() -> None:
    assert money.format(123456, "USD") == "USD 1,234.56"
    assert money.format(-5, "USD") == "-USD 0.05"
    assert money.format(5, "JPY") == "JPY 5"
    assert money.format(123456789, "KWD") == "KWD 123,456.789"
    assert money.format(0, "usd") == "USD 0.00"


@pytest.mark.django_db
def test_plat_f04_money_check_constraints() -> None:
    Payment.objects.create(amount_minor=100, currency="USD")
    with pytest.raises(IntegrityError), transaction.atomic():
        Payment.objects.create(amount_minor=100, currency="usd")
    with pytest.raises(IntegrityError), transaction.atomic():
        Payment.objects.create(amount_minor=100, currency="USD", fee_currency="U1")
    names = {c.name for c in Payment._meta.constraints}
    assert names == {"platform_testapp_payment_currency_iso4217", "platform_testapp_payment_fee_currency_iso4217"}
