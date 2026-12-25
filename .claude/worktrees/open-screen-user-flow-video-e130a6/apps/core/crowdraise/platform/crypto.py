"""AES-256-GCM encryption with a versioned key ring (PLAT-F11).

Token format: `v1:<kid>:<nonce_b64url>:<ciphertext_b64url>` (base64url without padding; the ciphertext includes the
GCM tag). `aad` binds a ciphertext to a context (the model field uses `app.model.field`), so a value copied to
another column fails to decrypt. New writes use the active key; older values keep decrypting while their kid stays in
`ENCRYPTION_KEYS`. Error messages never contain key material or plaintext.
"""

import base64
import binascii
import json
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

VERSION = "v1"
KEY_BYTES = 32
NONCE_BYTES = 12
KID_PATTERN = re.compile(r"^[a-z0-9]{1,16}$")


class DecryptionError(Exception):
    """A token could not be decrypted. The message says why in general terms only."""


def load_keyring(raw_keys: str, active_kid: str) -> tuple[dict[str, bytes], str]:
    """Validate `ENCRYPTION_KEYS` (JSON object kid -> base64 32-byte key) and the active kid.

    Raises `ImproperlyConfigured` naming the problem; the message never contains key material.
    """
    try:
        parsed = json.loads(raw_keys)
    except ValueError:
        raise ImproperlyConfigured("ENCRYPTION_KEYS must be a JSON object of key id to base64 key.") from None
    if not isinstance(parsed, dict) or not parsed:
        raise ImproperlyConfigured("ENCRYPTION_KEYS must be a non-empty JSON object of key id to base64 key.")
    keys: dict[str, bytes] = {}
    for kid, encoded in parsed.items():
        if not isinstance(kid, str) or not KID_PATTERN.fullmatch(kid):
            raise ImproperlyConfigured("ENCRYPTION_KEYS key ids must match [a-z0-9]{1,16}.")
        try:
            key = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) else b""
        except ValueError:
            raise ImproperlyConfigured(f"ENCRYPTION_KEYS key {kid!r} is not valid base64.") from None
        if len(key) != KEY_BYTES:
            raise ImproperlyConfigured(f"ENCRYPTION_KEYS key {kid!r} must decode to exactly {KEY_BYTES} bytes.")
        keys[kid] = key
    if active_kid not in keys:
        raise ImproperlyConfigured("ENCRYPTION_ACTIVE_KID must name a key present in ENCRYPTION_KEYS.")
    return keys, active_kid


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def active_kid() -> str:
    return str(settings.ENCRYPTION_ACTIVE_KID)


def encrypt(plaintext: bytes, *, aad: bytes = b"") -> str:
    """Encrypt with the active key and a fresh random 96-bit nonce."""
    kid = active_kid()
    nonce = os.urandom(NONCE_BYTES)
    ciphertext = AESGCM(settings.ENCRYPTION_KEYS[kid]).encrypt(nonce, plaintext, aad)
    return f"{VERSION}:{kid}:{_b64e(nonce)}:{_b64e(ciphertext)}"


def decrypt(token: str, *, aad: bytes = b"") -> bytes:
    parts = token.split(":") if isinstance(token, str) else []
    if len(parts) != 4:
        raise DecryptionError("malformed token")
    version, kid, nonce_text, ciphertext_text = parts
    if version != VERSION:
        raise DecryptionError("unsupported version")
    key = settings.ENCRYPTION_KEYS.get(kid)
    if key is None:
        raise DecryptionError("unknown key id")
    try:
        nonce, ciphertext = _b64d(nonce_text), _b64d(ciphertext_text)
    except (binascii.Error, ValueError):
        raise DecryptionError("malformed token") from None
    if len(nonce) != NONCE_BYTES:
        raise DecryptionError("malformed token")
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag:
        raise DecryptionError("integrity check failed") from None


def encrypt_str(text: str, *, aad: bytes = b"") -> str:
    return encrypt(text.encode("utf-8"), aad=aad)


def decrypt_str(token: str, *, aad: bytes = b"") -> str:
    try:
        return decrypt(token, aad=aad).decode("utf-8")
    except UnicodeDecodeError:
        raise DecryptionError("integrity check failed") from None


def is_encrypted(value: str) -> bool:
    return isinstance(value, str) and value.startswith(f"{VERSION}:") and len(value.split(":")) == 4


def token_kid(token: str) -> str | None:
    """The key id inside a token, or None if it is not one."""
    return token.split(":")[1] if is_encrypted(token) else None


def rotate(token: str, *, aad: bytes = b"") -> str:
    """Re-encrypt `token` with the active key. A token already on the active key is returned unchanged."""
    if token_kid(token) == active_kid():
        return token
    return encrypt(decrypt(token, aad=aad), aad=aad)
