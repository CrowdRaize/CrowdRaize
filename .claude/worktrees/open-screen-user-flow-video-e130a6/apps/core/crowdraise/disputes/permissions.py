from django.db.models import Q

from crowdraise.accounts.models import User
from crowdraise.contracts.selectors import admin_areas
from crowdraise.files.models import Document

from .models import Dispute


def party(user: User) -> Q:
    return Q(raised_by=user) | Q(other_party=user)


def can_read(user: User, document: Document) -> bool:
    ids = [str(document.pk)]
    rows = Dispute.objects.filter(Q(evidence__contains=ids) | Q(response_evidence__contains=ids))
    if "disputes" not in admin_areas(user):
        rows = rows.filter(party(user))
    return rows.exists()
