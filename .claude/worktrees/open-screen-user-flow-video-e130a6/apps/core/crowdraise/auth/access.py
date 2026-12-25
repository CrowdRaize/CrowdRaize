"""Object lookups that never reveal whether someone else's record exists."""

from typing import Any

from django.db.models import Model, QuerySet

from crowdraise.accounts.models import User
from crowdraise.platform.errors import DomainError


def get_object_for_user[M: Model](queryset: QuerySet[M], user: User, *, owner_field: str = "owner", **lookup: Any) -> M:
    """The object matching `lookup` that `user` owns (`getattr(obj, owner_field) == user`), else `404 not_found`.

    A missing object and someone else's object give the same answer, so a caller cannot probe for ids. Never 403.
    Objects shared between several users (deals, contracts) use a module service `for_participant(user, id)` that
    raises this same 404. Pass a queryset that is already scoped to the user and set `owner_field=""` to skip the
    owner comparison.
    """
    if owner_field:
        queryset = queryset.filter(**{owner_field: user})
    obj = queryset.filter(**lookup).first()
    if obj is None:
        raise DomainError("not_found", "Not found.", 404)
    return obj
