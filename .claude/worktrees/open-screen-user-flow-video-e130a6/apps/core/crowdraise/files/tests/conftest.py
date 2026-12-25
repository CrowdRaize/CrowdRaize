import base64
from collections.abc import Iterator

import pytest
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User
from crowdraise.files import s3, services

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


@pytest.fixture(scope="session", autouse=True)
def _bucket() -> None:
    """The tests talk to a real S3 (MinIO in Compose and CI); create the bucket when it is missing."""
    client = s3._client()
    try:
        client.head_bucket(Bucket=s3.bucket())
    except ClientError:
        client.create_bucket(Bucket=s3.bucket())
    except BotoCoreError as exc:  # pragma: no cover - environment problem, not a test failure to hide
        pytest.fail(f"S3 is unreachable at {settings.S3_ENDPOINT_URL!r}: {exc}")


@pytest.fixture(autouse=True)
def _clean_rules() -> Iterator[None]:
    """Each test starts with no access rules; the rules other modules registered at start-up are put back afterwards,
    so tests that run later (ONBD's KYC admin, PITCH artifacts) still find them."""
    saved = {kind: list(rules) for kind, rules in services._access_rules.items()}
    services.clear_access_rules()
    yield
    services.clear_access_rules()
    services._access_rules.update(saved)


@pytest.fixture
def owner() -> User:
    return User.objects.create_user("owner@example.com", role=Role.FOUNDER)


@pytest.fixture
def other() -> User:
    return User.objects.create_user("other@example.com", role=Role.INVESTOR)


@pytest.fixture
def api(owner: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(owner)
    return client


def as_user(user: User) -> APIClient:
    client = APIClient()
    client.force_authenticate(user)
    return client
