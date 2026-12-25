# mypy: ignore-errors
"""Fixtures for the ONBD tests: real Postgres, Redis and MinIO, fake providers."""

from collections.abc import Iterator
from typing import Any
from unittest import mock

import pytest
from django.core.cache import cache

from crowdraise.platform import rt


@pytest.fixture(autouse=True)
def _onbd_settings(settings: Any) -> None:
    settings.THROTTLE_GLOBAL = "100000/min"
    settings.THROTTLE_AUTH_IP = "100000/min"
    settings.THROTTLE_UPLOAD_USER = "100000/min"
    settings.THROTTLE_AI_USER = "100000/min"


@pytest.fixture(autouse=True)
def realtime() -> Iterator[mock.MagicMock]:
    """`rt.publish` is recorded instead of reaching Redis Pub/Sub."""
    with mock.patch.object(rt, "publish") as patched:
        yield patched


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    cache.clear()


@pytest.fixture(scope="session", autouse=True)
def _bucket() -> None:
    from botocore.exceptions import ClientError

    from crowdraise.files import s3

    client = s3._client()
    try:
        client.head_bucket(Bucket=s3.bucket())
    except ClientError:
        client.create_bucket(Bucket=s3.bucket())


@pytest.fixture
def set_setting() -> Any:
    """`platform_settings.set` with a fixed reason; the database rollback resets it after each test."""
    from crowdraise.platform import settings as platform_settings

    def apply(key: str, value: Any) -> None:
        platform_settings.set(key, value, actor=None, reason="set by an ONBD test")

    return apply


@pytest.fixture
def fake_identity() -> Iterator[Any]:
    from crowdraise.onboarding.identity import FakeIdentityCheck
    from crowdraise.platform.providers import testing

    fake = FakeIdentityCheck()
    with testing.override("identity_check", fake):
        yield fake


@pytest.fixture
def fake_accreditation() -> Iterator[Any]:
    from crowdraise.onboarding.accreditation import FakeAccreditationProvider
    from crowdraise.platform.providers import testing

    fake = FakeAccreditationProvider()
    with testing.override("accreditation", fake):
        yield fake


@pytest.fixture
def kyc_admin() -> Any:
    from crowdraise.auth.tests.factories import AdminFactory
    from crowdraise.onboarding.tests.helpers import api

    return api(AdminFactory(permissions=["kyc"]))


@pytest.fixture
def other_admin() -> Any:
    from crowdraise.auth.tests.factories import AdminFactory
    from crowdraise.onboarding.tests.helpers import api

    return api(AdminFactory(permissions=["moderation"]))


@pytest.fixture
def sign_webhook() -> Any:
    from crowdraise.onboarding.accreditation import simulate_webhook

    def make(provider_ref: str, outcome: str = "verified", **kw: Any) -> tuple[bytes, dict[str, str]]:
        return simulate_webhook(provider_ref, outcome, **kw)

    return make


# AUTH's mail and notification fixtures, so ONBD tests can assert on the mandatory in-app and email notices.
from crowdraise.auth.tests.conftest import (  # noqa: E402, F401 - imported for the fixtures
    _auth_test_settings,
    _inline_tasks,
    drain,
    mailbox,
)
