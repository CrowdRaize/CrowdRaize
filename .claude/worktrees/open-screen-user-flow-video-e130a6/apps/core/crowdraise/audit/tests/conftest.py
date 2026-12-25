import pytest

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth.models import AdminProfile


@pytest.fixture
def staff() -> User:
    """An admin with the `audit` permission (AUTH-F10 replaced the temporary `is_staff` gate)."""
    user = User.objects.create_user("staff@example.com", role=Role.ADMIN, status=UserStatus.ACTIVE, is_staff=True)
    AdminProfile.objects.create(user=user, permissions=["audit"])
    return user


@pytest.fixture
def founder() -> User:
    return User.objects.create_user("founder@example.com", role=Role.FOUNDER, status=UserStatus.ACTIVE)
