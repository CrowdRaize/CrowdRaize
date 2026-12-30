# ruff: noqa: E501
"""Issuer details and Form D tracking (PITCH-F14). CrowdRaise reminds and records; it never files Form D."""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.notifications.services import notify
from crowdraise.platform.errors import DomainError
from crowdraise.startups.models import Startup, StartupStatus

US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split()
)
FORM_D_DAYS = 15
FIRST_SALE_STATES = frozenset({"PARTIALLY_FUNDED", "COOLING_OFF"})
REMINDER = "CrowdRaise reminds you but doesn't file Form D for you."
_EIN = re.compile(r"^\d{2}-?\d{7}$")


def _bad(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def normalise_ein(value: Any) -> str:
    text = str(value or "").strip()
    if not _EIN.fullmatch(text):
        raise _bad("ein", "An EIN has nine digits, for example 12-3456789.")
    digits = text.replace("-", "")
    return f"{digits[:2]}-{digits[2:]}"


def mask(ein: str | None) -> str | None:
    return None if not ein else f"••-•••{ein[-4:]}"


def issuer_complete(startup: Startup) -> bool:
    return bool(startup.legal_entity_name and startup.entity_state and startup.ein)


def issuer_view(startup: Startup) -> dict[str, Any]:
    return {
        "legal_entity_name": startup.legal_entity_name,
        "entity_state": startup.entity_state,
        "ein_masked": mask(startup.ein),
        "ein_last4_set": bool(startup.ein),
    }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value else None


def form_d_view(startup: Startup) -> dict[str, Any]:
    return {
        "due_at": _iso(startup.form_d_due_at),
        "reference": startup.form_d_reference,
        "filed_at": _iso(startup.form_d_filed_at),
    }


def update_issuer(startup: Startup, data: dict[str, Any], *, actor: User) -> Startup:
    if startup.status == StartupStatus.CLOSED:
        raise DomainError("startup_closed", "A closed startup cannot be changed.", 409)
    first_save = not issuer_complete(startup) and not any(
        (startup.legal_entity_name, startup.entity_state, startup.ein)
    )
    fields = ("legal_entity_name", "entity_state", "ein")
    if first_save:
        missing = [f for f in fields if data.get(f) in (None, "")]
        if missing:
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {f: ["This field is required."] for f in missing}}
            )
    clean: dict[str, Any] = {}
    if "legal_entity_name" in data:
        name = str(data["legal_entity_name"] or "").strip()
        if not 2 <= len(name) <= 120:
            raise _bad("legal_entity_name", "Use 2 to 120 characters.")
        clean["legal_entity_name"] = name
    if "entity_state" in data:
        state = str(data["entity_state"] or "").strip().upper()
        if state not in US_STATES:
            raise _bad("entity_state", "Use a US state code or DC.")
        clean["entity_state"] = state
    if "ein" in data:
        clean["ein"] = normalise_ein(data["ein"])
    changed = [f for f, v in clean.items() if getattr(startup, f) != v]
    with transaction.atomic():
        for f in changed:
            setattr(startup, f, clean[f])
        if changed:
            startup.save_with_version(startup.version, update_fields=changed)
            audit.record(
                actor=actor, action="startup.issuer_updated", target_type="startup", target_id=startup.pk,
                data={"fields": changed},
            )  # fmt: skip
            events.emit("startup.updated", {"startup_id": str(startup.pk), "changed_fields": ["issuer"]})
    return startup


def reveal_ein(startup: Startup, *, actor: User) -> str:
    if not startup.ein:
        raise DomainError("not_found", "Not found.", 404)
    audit.record(actor=actor, action="startup.ein_viewed", target_type="startup", target_id=startup.pk)
    return str(startup.ein)


def record_form_d(startup: Startup, *, reference: str, filed_on: date, actor: User) -> Startup:
    if startup.form_d_due_at is None:
        raise DomainError("form_d_not_due", "Form D is not due yet.", 409)
    reference = reference.strip()
    if not 1 <= len(reference) <= 50:
        raise _bad("reference", "Use 1 to 50 characters.")
    if filed_on > timezone.now().date():
        raise _bad("filed_at", "The filing date cannot be in the future.")
    with transaction.atomic():
        startup.form_d_reference = reference
        startup.form_d_filed_at = datetime(filed_on.year, filed_on.month, filed_on.day, tzinfo=UTC)
        startup.save_with_version(startup.version, update_fields=["form_d_reference", "form_d_filed_at"])
        audit.record(actor=actor, action="startup.form_d_recorded", target_type="startup", target_id=startup.pk)
    return startup


def _notify(startup: Startup, key: str, headline: str) -> None:
    notify(
        startup.owner_id, "form_d.reminder", body=f"{headline} {REMINDER}",
        payload={"startup_id": str(startup.pk)}, path=f"/startups/{startup.pk}/issuer", dedupe_key=f"form-d:{startup.pk}:{key}",
    )  # fmt: skip


def start_clock(startup_id: str) -> None:
    """First sale: due in 15 days; reminder day 1. Idempotent."""
    with transaction.atomic():
        startup = Startup.objects.select_for_update(no_key=True).filter(pk=startup_id).first()
        if startup is None or startup.form_d_due_at is not None:
            return
        startup.form_d_due_at = timezone.now() + timedelta(days=FORM_D_DAYS)
        startup.save_with_version(startup.version, update_fields=["form_d_due_at"])
        audit.record(actor=None, action="startup.form_d_due", target_type="startup", target_id=startup.pk)
        _notify(startup, "d1", "Your first investment came in, so Form D is due within 15 days.")


def send_reminders(now: datetime | None = None) -> dict[str, int]:
    now = now or timezone.now()
    sent = {"d10": 0, "overdue": 0}
    for startup in Startup.objects.filter(form_d_due_at__isnull=False, form_d_filed_at__isnull=True).select_related(
        "owner"
    ):
        assert startup.form_d_due_at is not None  # noqa: S101
        first_sale = startup.form_d_due_at - timedelta(days=FORM_D_DAYS)
        with transaction.atomic():
            if now >= startup.form_d_due_at:
                _notify(startup, "overdue", "Your Form D is overdue.")
                sent["overdue"] += 1
            elif now >= first_sale + timedelta(days=10):
                _notify(startup, "d10", "Your Form D is due soon.")
                sent["d10"] += 1
    return sent
