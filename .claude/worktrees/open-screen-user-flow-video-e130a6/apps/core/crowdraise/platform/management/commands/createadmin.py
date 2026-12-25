"""Create the first (or another) admin on a deployment (PLAT-F19). There is no public admin sign-up."""

import sys
from getpass import getpass
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus, normalize_email_address
from crowdraise.audit import services as audit
from crowdraise.platform import seed

MIN_PASSWORD_LENGTH = 12


class Command(BaseCommand):
    help = "Create an active admin user."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", required=True)
        parser.add_argument("--super", action="store_true", help="Mark as Super Admin (applied by AUTH-F10's hook).")
        parser.add_argument("--full-name", default="")
        parser.add_argument("--password-stdin", action="store_true", help="Read the password from standard input.")

    def handle(self, *args: Any, **options: Any) -> None:
        email = normalize_email_address(options["email"])
        if User.objects.filter(email=email).exists():
            raise CommandError("A user with this email already exists.")
        password = self._password(options["password_stdin"])
        if len(password) < MIN_PASSWORD_LENGTH:
            raise CommandError(f"The password must be at least {MIN_PASSWORD_LENGTH} characters.")
        is_super: bool = options["super"]
        with transaction.atomic():
            user = User.objects.create_user(
                email,
                password,
                role=Role.ADMIN,
                status=UserStatus.ACTIVE,
                full_name=options["full_name"],
                is_staff=True,
                email_verified_at=timezone.now(),
            )
            for hook in seed.admin_created_hooks:
                hook(user, is_super)
            audit.record(
                actor=None,
                action="admin.created",
                target_type="user",
                target_id=user.pk,
                data={"user_id": str(user.pk), "super": is_super, "via": "createadmin"},
            )
        self.stdout.write(f"Created admin {user.pk}.")
        base = str(settings.FRONTEND_BASE_URL).rstrip("/")
        self.stdout.write(f"Sign in at {base}/admin/login and set up your authenticator app.")

    def _password(self, from_stdin: bool) -> str:
        if from_stdin:
            return sys.stdin.readline().rstrip("\r\n")
        first = getpass("Password: ")
        if first != getpass("Password (again): "):
            raise CommandError("The passwords do not match.")
        return first
