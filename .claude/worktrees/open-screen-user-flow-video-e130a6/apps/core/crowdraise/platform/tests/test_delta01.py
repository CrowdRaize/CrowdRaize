"""PLAT-DELTA-01 delta tests (PLAT-DT01 to DT06; DT07 waits for AUTH-F07's status service)."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from unittest import mock

import pytest
from django.core.cache import cache
from django.test import Client
from pytest_django import Settings as SettingsWrapper
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User
from crowdraise.files import s3, s3_cors
from crowdraise.notifications.catalog import CATALOG, CATEGORIES, category_of
from crowdraise.notifications.models import Notification
from crowdraise.platform import providers, public_config, rt
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.models import AiBudgetPeriod

pytestmark = pytest.mark.django_db

ORIGIN = "http://localhost:5173"


@pytest.fixture(autouse=True)
def _fresh_cache() -> Iterator[None]:
    cache.delete(public_config.BUDGET_CACHE_KEY)
    yield
    cache.delete(public_config.BUDGET_CACHE_KEY)
    public_config._features.clear()


def config(client: Client) -> dict[str, Any]:
    response = client.get("/api/v1/config")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def set_period_level(level: str) -> None:
    month = f"{datetime.now(UTC):%Y-%m}"
    AiBudgetPeriod.objects.update_or_create(
        month=month, defaults={"level": level, "budget_minor": 1000, "currency": "USD", "spent_minor": 900}
    )
    cache.delete(public_config.BUDGET_CACHE_KEY)


def test_plat_dt01_config_defaults(client: Client) -> None:
    body = config(client)
    assert body["payment_provider"] == "fake" and body["support_email"] is None
    features = body["features"]
    assert features["ai_budget_level"] == "normal" and features["ai_paused_until"] is None
    assert features["social_providers"] == ["google", "linkedin"]  # fake mode offers both (AUTH-F06)
    assert all(key == key.lower() for key in features)
    assert {"held_payments_enabled", "legal_drafting_mode", "charging_enabled", "upgrade_tier_enabled"} <= set(features)
    assert not AiBudgetPeriod.objects.exists()  # reading the config never creates a period


def test_plat_dt01_payment_provider_and_support_email(client: Client, settings: SettingsWrapper) -> None:
    assert public_config.payment_provider({"payments": "real"}) == "stripe"
    assert public_config.payment_provider({"payments": "fake"}) == "fake"
    assert public_config.payment_provider({}) == "fake"
    for value, expected in (("help@crowdraise.app", "help@crowdraise.app"), ("not an email", None), ("", None)):
        settings.SUPPORT_EMAIL = value
        assert config(client)["support_email"] == expected


@pytest.mark.parametrize("level", ["degrade_1", "degrade_2", "essential_only"])
def test_plat_dt02_paused_levels_report_the_end_date(client: Client, level: str) -> None:
    set_period_level(level)
    features = config(client)["features"]
    now = datetime.now(UTC)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    assert features["ai_budget_level"] == level
    assert features["ai_paused_until"] == f"{year:04d}-{month:02d}-01T00:00:00Z"
    text = str(config(client))
    assert "900" not in text and "1000" not in text  # no spend or budget amounts


def test_plat_dt02_alert_is_not_paused_and_level_is_cached(client: Client) -> None:
    set_period_level("alert")
    assert config(client)["features"]["ai_paused_until"] is None
    AiBudgetPeriod.objects.update(level="essential_only")  # no cache reset: the old value is served for 30 s
    assert config(client)["features"]["ai_budget_level"] == "alert"
    cache.delete(public_config.BUDGET_CACHE_KEY)
    assert config(client)["features"]["ai_budget_level"] == "essential_only"


def test_plat_dt01_feature_hook(client: Client) -> None:
    public_config.register_public_feature("social_providers", lambda: ["google"])
    assert config(client)["features"]["social_providers"] == ["google"]


def test_plat_dt01_failing_hook_is_omitted(client: Client) -> None:
    def boom() -> list[str]:
        raise RuntimeError("down")

    public_config.register_public_feature("social_providers", boom)
    public_config.register_public_feature("extra_flag", lambda: True)
    features = config(client)["features"]
    assert "social_providers" not in features and features["extra_flag"] is True


def test_plat_dt01_admin_settings_keep_registry_names() -> None:
    assert "HELD_PAYMENTS_ENABLED" in platform_settings.public()
    assert "held_payments_enabled" not in platform_settings.public()


def test_plat_dt03_preflight_allows_the_client_headers(client: Client, settings: SettingsWrapper) -> None:
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN]
    response = client.options(
        "/api/v1/config",
        HTTP_ORIGIN=ORIGIN,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="idempotency-key,x-client,x-client-version,x-request-id,authorization",
    )
    assert response.status_code == 200
    allowed = {h.strip() for h in response["Access-Control-Allow-Headers"].split(",")}
    assert {"idempotency-key", "x-client", "x-client-version", "x-request-id", "authorization"} <= allowed
    assert response["Access-Control-Allow-Origin"] == ORIGIN
    assert response["Access-Control-Allow-Credentials"] == "true"
    assert response["Access-Control-Max-Age"] == "600"


def test_plat_dt03_disallowed_origin_gets_no_cors_headers(client: Client, settings: SettingsWrapper) -> None:
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN]
    response = client.options(
        "/api/v1/config",
        HTTP_ORIGIN="https://evil.example",
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
    )
    assert "Access-Control-Allow-Origin" not in response


def test_plat_dt03_normal_call_exposes_the_response_headers(client: Client, settings: SettingsWrapper) -> None:
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN]
    response = client.get("/api/v1/config", HTTP_ORIGIN=ORIGIN)
    exposed = {h.strip().lower() for h in response["Access-Control-Expose-Headers"].split(",")}
    assert {"x-request-id", "retry-after", "idempotent-replayed"} <= exposed
    assert response["X-Request-ID"]


def test_plat_dt04_presigned_urls_use_the_public_endpoint(settings: SettingsWrapper) -> None:
    settings.S3_ENDPOINT_URL = "http://minio:9000"
    settings.S3_PUBLIC_ENDPOINT_URL = "http://localhost:9000"
    post = s3.presign_post("k/1", "image/png", 1000)
    assert post["url"].startswith("http://localhost:9000/")
    assert s3.presign_get("k/1", "a.png").startswith("http://localhost:9000/")
    assert s3._client()._endpoint.host == "http://minio:9000"  # server-side calls keep the internal address


def test_plat_dt04_bucket_cors_document(settings: SettingsWrapper) -> None:
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN, "https://app.crowdraise.app"]
    [rule] = s3_cors.cors_configuration()["CORSRules"]
    assert rule["AllowedOrigins"] == [ORIGIN, "https://app.crowdraise.app"]
    assert rule["AllowedMethods"] == ["GET", "HEAD", "POST", "PUT"]
    assert rule["AllowedHeaders"] == ["*"] and rule["ExposeHeaders"] == ["ETag"] and rule["MaxAgeSeconds"] == 600
    settings.CORS_ALLOWED_ORIGINS = []
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        s3_cors.apply()


def test_plat_dt04_apply_calls_put_bucket_cors(settings: SettingsWrapper) -> None:
    settings.CORS_ALLOWED_ORIGINS = [ORIGIN]
    with mock.patch.object(s3, "_client") as client:
        assert s3_cors.apply() == "applied"
    client.return_value.put_bucket_cors.assert_called_once()


@pytest.fixture
def user() -> User:
    return User.objects.create_user("person@example.com", role=Role.FOUNDER)


def api_for(user: User) -> APIClient:
    api = APIClient()
    api.force_authenticate(user)
    return api


def test_plat_dt05_list_has_payload_and_read_pushes(user: User) -> None:
    row = Notification.objects.create(
        user=user, type="artifact.ready", title="T", body="b", payload={"artifact_id": "a1"}, dedupe_key="d1"
    )
    Notification.objects.create(user=user, type="artifact.ready", title="T", body="b2", dedupe_key="d2")
    api = api_for(user)
    items = {i["id"]: i for i in api.get("/api/v1/notifications").json()["results"]}
    assert items[str(row.pk)]["payload"] == {"artifact_id": "a1"}
    with mock.patch.object(rt, "publish") as publish:
        assert api.post(f"/api/v1/notifications/{row.pk}/read").status_code == 200
        assert api.post(f"/api/v1/notifications/{row.pk}/read").status_code == 200  # no change, no push
        assert api.post("/api/v1/notifications/read-all").json() == {"updated": 1}
        assert api.post("/api/v1/notifications/read-all").json() == {"updated": 0}
    assert [c.args for c in publish.call_args_list] == [
        (f"user:{user.pk}", "notification.read", {"id": str(row.pk)}),
        (f"user:{user.pk}", "notification.read_all", {"updated": 1}),
    ]


@pytest.mark.parametrize("value", ["yes", "1", "", "TRUE"])
def test_plat_dt05_unread_filter_rejects_other_values(user: User, value: str) -> None:
    response = api_for(user).get("/api/v1/notifications", {"unread": value})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"
    assert "unread" in response.json()["error"]["details"]["fields"]


def test_plat_dt05_limit_is_validated(user: User) -> None:
    api = api_for(user)
    assert api.get("/api/v1/notifications?limit=100").status_code == 200
    assert api.get("/api/v1/notifications?limit=101").status_code == 400
    assert api.get("/api/v1/notifications?limit=0").status_code == 400


def test_plat_dt06_every_type_has_exactly_one_category() -> None:
    prefixes = [p for _, (_, group) in CATEGORIES.items() for p in group]
    assert len(prefixes) == len(set(prefixes))  # a prefix is listed in one group only
    for event_type, spec in CATALOG.items():
        assert spec.category == category_of(event_type) and spec.category in CATEGORIES
    assert {spec.category for spec in CATALOG.values()} <= set(CATEGORIES)
    with pytest.raises(KeyError):
        category_of("brand_new.type")  # a type with an unlisted prefix cannot enter the catalogue


def test_plat_dt06_preferences_rows_carry_the_category(user: User) -> None:
    rows = api_for(user).get("/api/v1/notifications/preferences").json()["preferences"]
    by_type = {r["event_type"]: r for r in rows}
    assert by_type["deal.created"]["category"] == "deals" and by_type["deal.created"]["category_title"] == "Deals"
    assert by_type["ai_budget.level_changed"]["category"] == "system"
    assert by_type["security.new_login"]["category_title"] == "Account & security"
    assert all(r["category"] in CATEGORIES and r["category_title"] for r in rows)


def test_plat_dt06_unused_provider_import_guard() -> None:
    assert providers.modes()  # keeps the providers import honest: payment_provider reads these modes
