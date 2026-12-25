"""The password policy (module rule 1): 12 to 128 characters, not the email, not in the common-password list."""

from pathlib import Path

from crowdraise.platform.errors import DomainError

MIN_LENGTH, MAX_LENGTH = 12, 128
COMMON_PASSWORDS_FILE = Path(__file__).resolve().parent / "data" / "common-passwords.txt"


def _load_common() -> frozenset[str]:
    return frozenset(line for line in COMMON_PASSWORDS_FILE.read_text(encoding="utf-8").splitlines() if line)


COMMON_PASSWORDS = _load_common()


def _weak(reason: str) -> DomainError:
    return DomainError("weak_password", reason, 400, {"fields": {"password": [reason]}})


def validate_password(password: str, *, email: str) -> None:
    """Raise `weak_password` (400) with the reason under `details.fields.password`."""
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise _weak(f"Use {MIN_LENGTH} to {MAX_LENGTH} characters.")
    if password.lower() == email.strip().lower():
        raise _weak("Don't use your email as your password.")
    if password.lower() in COMMON_PASSWORDS:
        raise _weak("This password is too common.")
