"""PLAT-F04 tests: the custom User model (fields only)."""

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction

from crowdraise.accounts.models import Role, User, UserStatus


@pytest.mark.django_db
def test_plat_f04_t02_email_normalised_and_case_insensitive_unique() -> None:
    user = User.objects.create_user("A@B.com", role=Role.FOUNDER)
    assert user.email == "a@b.com"
    assert User.objects.get(email="a@b.com").pk == user.pk
    assert User.objects.get(email="A@B.COM").pk == user.pk  # citext lookup
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("a@b.com", role=Role.INVESTOR)


@pytest.mark.django_db
def test_plat_f04_citext_unique_at_database_level() -> None:
    User.objects.create_user("case@example.com", role=Role.FOUNDER)
    with pytest.raises(IntegrityError), transaction.atomic():
        # Bypasses save(): the database itself rejects a differently-cased duplicate.
        User.objects.bulk_create([User(email="CASE@example.com", role=Role.FOUNDER)])


@pytest.mark.django_db
def test_plat_f04_t03_user_defaults() -> None:
    user = User.objects.create_user("x@y.com", role="founder")
    assert user.status == UserStatus.PENDING_EMAIL
    assert user.token_version == 0
    assert user.is_staff is False
    assert user.email_verified_at is None
    assert user.deleted_at is None
    assert user.country is None
    assert user.full_name == ""
    assert not user.has_usable_password()


def test_plat_f04_user_model_configuration() -> None:
    assert get_user_model() is User
    assert User.USERNAME_FIELD == "email"
    assert User.REQUIRED_FIELDS == ["role"]
    assert [c for c, _ in Role.choices] == ["founder", "investor", "engineer", "admin", "unassigned"]
    assert [c for c, _ in UserStatus.choices] == [
        "pending_email",
        "pending_onboarding",
        "pending_verification",
        "active",
        "rejected",
        "suspended",
        "deactivated",
    ]


@pytest.mark.django_db
def test_plat_f04_email_column_is_citext() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT udt_name FROM information_schema.columns "
            "WHERE table_name = 'accounts_user' AND column_name = 'email'"
        )
        assert cursor.fetchone() == ("citext",)


@pytest.mark.django_db
def test_plat_f04_country_upper_case_and_constraints() -> None:
    user = User.objects.create_user("c@d.com", role=Role.INVESTOR, country="us")
    assert user.country == "US"
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(email="bad-role@d.com", role="superhero")])
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(email="bad-country@d.com", role=Role.FOUNDER, country="u1")])


@pytest.mark.django_db
def test_plat_f04_create_user_requires_email_and_role() -> None:
    with pytest.raises(ValueError, match="email"):
        User.objects.create_user("", role=Role.FOUNDER)
    with pytest.raises(ValueError, match="role"):
        User.objects.create_user("r@s.com")


@pytest.mark.django_db
def test_plat_f04_create_superuser() -> None:
    admin = User.objects.create_superuser("Admin@Example.com", "pw-for-tests-only")
    assert (admin.email, admin.role, admin.status) == ("admin@example.com", "admin", "active")
    assert admin.is_staff and admin.is_superuser
    assert admin.check_password("pw-for-tests-only")


def test_plat_f04_str_has_no_personal_data() -> None:
    user = User(email="private@example.com", role=Role.FOUNDER)
    assert "private" not in str(user)


@pytest.mark.django_db
def test_plat_f04_no_missing_migrations() -> None:
    """Model changes must ship with their migration (test-only models are excluded; they never get migrations)."""
    from django.core.management import call_command

    call_command("makemigrations", "accounts", "platform", "--check", "--dry-run", verbosity=0)
