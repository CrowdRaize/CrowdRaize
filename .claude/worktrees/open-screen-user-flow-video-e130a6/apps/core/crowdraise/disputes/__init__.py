from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from .models import Dispute
    from .registry import Freeze, Resolve


def has_open_contract_dispute(contract_id: UUID) -> bool:
    from .models import OPEN, Dispute

    return Dispute.objects.filter(OPEN, contract_id=contract_id).exists()


def raise_(**kwargs: Any) -> "Dispute":
    from .services import raise_ as create

    return create(**kwargs)


def register_subject(subject_type: str, *, resolve: "Resolve", freeze: "Freeze | None" = None) -> None:
    from .registry import register_subject as register

    register(subject_type, resolve=resolve, freeze=freeze)
