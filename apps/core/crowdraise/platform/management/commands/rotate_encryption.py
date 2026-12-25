"""Re-encrypt every value of one encrypted field with the active key (PLAT-F11)."""

from typing import Any

import structlog
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection, transaction

from crowdraise.platform import crypto
from crowdraise.platform.fields import EncryptedTextField

logger = structlog.get_logger(__name__)


class Command(BaseCommand):
    help = "Re-encrypt rows of an encrypted field whose key id is not the active one."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--model", required=True, help="app_label.Model")
        parser.add_argument("--field", required=True, help="name of an EncryptedTextField or EncryptedJSONField")
        parser.add_argument("--batch", type=int, default=500)

    def handle(self, *args: Any, **options: Any) -> None:
        label, name = options["model"], options["field"]
        try:
            model = apps.get_model(label)
            field = model._meta.get_field(name)
        except (LookupError, ValueError) as exc:
            raise CommandError(f"Unknown model or field: {exc}") from None
        if not isinstance(field, EncryptedTextField):
            raise CommandError(f"{label}.{name} is not an encrypted field.")
        batch = max(1, options["batch"])
        quote = connection.ops.quote_name
        table, column = quote(model._meta.db_table), quote(str(field.column))
        pk_field = model._meta.pk
        assert pk_field is not None  # noqa: S101 - every concrete model has a primary key
        pk = quote(str(pk_field.column))
        active_prefix = f"{crypto.VERSION}:{crypto.active_kid()}:%"
        # Identifiers come from model metadata and are quoted by the database backend; every value is a parameter.
        select = (
            f"SELECT {pk}, {column} FROM {table} WHERE {column} IS NOT NULL AND {column} NOT LIKE %s "  # noqa: S608  # nosec B608
            f"AND ({pk}::text) > %s ORDER BY {pk}::text LIMIT %s FOR UPDATE SKIP LOCKED"
        )
        update = f"UPDATE {table} SET {column} = %s WHERE {pk} = %s"  # noqa: S608  # nosec B608
        rotated = failed = 0
        last = ""
        while True:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(select, [active_prefix, last, batch])
                rows = cursor.fetchall()
                for row_pk, token in rows:
                    try:
                        new_token = crypto.rotate(token, aad=field.aad)
                    except crypto.DecryptionError as exc:
                        failed += 1
                        logger.error("crypto.rotate_failed", model=label, field=name, reason=str(exc))
                        continue
                    cursor.execute(update, [new_token, row_pk])
                    rotated += 1
            if len(rows) < batch:
                break
            last = str(rows[-1][0])
        logger.info("crypto.rotated", model=label, field=name, rotated=rotated, failed=failed)
        self.stdout.write(f"Rotated {rotated} value(s); {failed} failed.")
        if failed:
            raise CommandError(f"{failed} value(s) could not be decrypted and were left unchanged.")
