from django.db.models import Q

from crowdraise import events
from crowdraise.audit import services as audit
from crowdraise.auth.models import AdminProfile
from crowdraise.notifications import notify

from .models import Dispute


def raised(d: Dispute) -> None:
    data = {
        "subject_type": d.subject_type,
        "subject_id": str(d.subject_id),
        "contract_id": str(d.contract_id) if d.contract_id else None,
        "kind": d.kind,
    }
    audit.record(actor=d.raised_by, action="dispute.raised", target_type="dispute", target_id=d.pk, data=data)
    key = f"dispute.raised:{d.pk}"
    events.emit(
        "dispute.raised",
        {**data, "dispute_id": str(d.pk), "raised_by_id": str(d.raised_by_id), "other_party_id": str(d.other_party_id)},
        dedupe_key=key,
    )
    body = (
        "A dispute was raised on your contract. Releases are frozen until CrowdRaise reviews it."
        if d.freezes_contract
        else f"A dispute was raised on a {d.subject_type} that involves you."
    )
    notify(d.other_party_id, "dispute.raised", body=body, path=f"/disputes/{d.pk}", dedupe_key=key)
    areas = Q(is_super_admin=True) | Q(permissions__contains=["disputes"])
    if d.subject_type == "purchase":  # MKT-F13
        areas |= Q(permissions__contains=["marketplace"])
    admins = AdminProfile.objects.filter(
        areas,
        deactivated_at=None,
        user__status="active",
        user__role="admin",
    ).exclude(user_id=d.raised_by_id)
    for uid in admins.values_list("user_id", flat=True):
        notify(
            uid, "dispute.raised", body="A new dispute needs review.", path=f"/admin/disputes/{d.pk}", dedupe_key=key
        )
