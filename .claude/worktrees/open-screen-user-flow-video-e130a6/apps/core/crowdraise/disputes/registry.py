from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from crowdraise.accounts.models import User
from crowdraise.contracts.models import Contract
from crowdraise.platform.errors import DomainError

from .models import SUBJECTS, Dispute


@dataclass(frozen=True)
class SubjectContext:
    contract: Contract | None
    purchase_id: UUID | None
    other_party_id: UUID
    frozen_amount_minor: int
    currency: str
    window_open: bool
    window_ends_at: datetime | None
    freezes_contract: bool


Resolve = Callable[[UUID, User], SubjectContext | None]
Freeze = Callable[[Dispute], None]


@dataclass(frozen=True)
class Subject:
    resolve: Resolve
    freeze: Freeze | None


_subjects: dict[str, Subject] = {}


def register_subject(subject_type: str, *, resolve: Resolve, freeze: Freeze | None = None) -> None:
    if subject_type not in SUBJECTS or subject_type in _subjects:
        raise ValueError(f"Unknown or duplicate dispute subject {subject_type}")
    _subjects[subject_type] = Subject(resolve, freeze)


def get(subject_type: str) -> Subject:
    if subject_type not in SUBJECTS:
        raise DomainError(
            "validation_error", "Invalid subject.", 400, {"fields": {"subject_type": ["Unknown subject."]}}
        )
    if subject_type not in _subjects:
        raise DomainError("subject_type_unavailable", "Subject unavailable.", 422)
    return _subjects[subject_type]
