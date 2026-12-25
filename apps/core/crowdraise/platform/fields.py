"""Model fields that encrypt on save and decrypt on load (PLAT-F11).

The column holds the token from `crypto.encrypt`. The value is bound to its column through the AAD
`<app_label>.<model_name>.<field_name>`. Encrypted columns cannot be filtered or searched (only `isnull`), because
every encryption has a fresh nonce; use a separate keyed hash column when a lookup is needed.
"""

import json
from typing import TYPE_CHECKING, Any

from django.core.exceptions import FieldError
from django.db import models
from django.db.backends.base.base import BaseDatabaseWrapper

from crowdraise.platform import crypto

# Field classes are generic only in django-stubs, not at run time.
if TYPE_CHECKING:
    _TextFieldBase = models.TextField[Any, Any]
else:
    _TextFieldBase = models.TextField


class EncryptedTextField(_TextFieldBase):
    description = "Text encrypted at rest (AES-256-GCM)"

    @property
    def aad(self) -> bytes:
        meta = self.model._meta
        return f"{meta.app_label}.{meta.model_name}.{self.name}".encode()

    def _serialize(self, value: Any) -> str:
        return str(value)

    def _deserialize(self, text: str) -> Any:
        return text

    def get_prep_value(self, value: Any) -> Any:
        if value is None:
            return None
        return crypto.encrypt_str(self._serialize(value), aad=self.aad)

    def from_db_value(self, value: Any, expression: Any, connection: BaseDatabaseWrapper) -> Any:
        if value is None:
            return None
        return self._deserialize(crypto.decrypt_str(value, aad=self.aad))

    def to_python(self, value: Any) -> Any:
        return value

    def get_lookup(self, lookup_name: str) -> Any:
        if lookup_name != "isnull":
            raise FieldError("Encrypted fields cannot be queried")
        return super().get_lookup(lookup_name)

    def get_transform(self, lookup_name: str) -> Any:
        raise FieldError("Encrypted fields cannot be queried")


class EncryptedJSONField(EncryptedTextField):
    """Any JSON-serialisable value, stored as encrypted JSON text. Use `null=True` and `None` for "no value"."""

    description = "JSON encrypted at rest (AES-256-GCM)"

    def _serialize(self, value: Any) -> str:
        return json.dumps(value, separators=(",", ":"), sort_keys=True)

    def _deserialize(self, text: str) -> Any:
        return json.loads(text)
