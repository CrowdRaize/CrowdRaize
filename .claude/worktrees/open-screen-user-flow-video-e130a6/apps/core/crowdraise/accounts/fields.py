"""Case-insensitive email column on Postgres `citext`.

`django.contrib.postgres.fields.CITextField` was removed in Django 5.1 (only a migration stub remains), so this is the
minimal replacement: an EmailField (form/serializer validation, max length 254) whose column type is `citext`.
Uniqueness and equality lookups are therefore case-insensitive in the database itself.
"""

from typing import TYPE_CHECKING

from django.db import models
from django.db.backends.base.base import BaseDatabaseWrapper

# Field classes are generic only in django-stubs, not at run time.
if TYPE_CHECKING:
    _EmailFieldBase = models.EmailField[str, str]
else:
    _EmailFieldBase = models.EmailField


class CIEmailField(_EmailFieldBase):
    description = "Case-insensitive email address (Postgres citext)"

    def db_type(self, connection: BaseDatabaseWrapper) -> str:
        return "citext"
