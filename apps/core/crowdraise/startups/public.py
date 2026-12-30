# ruff: noqa: E501
"""Publish and the public pitch view (PITCH-F08)."""

from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.platform.errors import DomainError
from crowdraise.startups import pitch_steps as ps
from crowdraise.startups import publish_checks
from crowdraise.startups import services as startups
from crowdraise.startups.artifacts import KIND_ORDER
from crowdraise.startups.context import get_context
from crowdraise.startups.models import PUBLIC_STATUSES, Artifact, ModerationState, PitchSession, Startup, StartupStatus


def publish(startup: Startup, user: User, *, reviewed_flagged: bool = False) -> Startup:
    with transaction.atomic():
        locked = Startup.objects.select_for_update(no_key=True).select_related("owner").get(pk=startup.pk)
        if locked.status in PUBLIC_STATUSES:
            raise DomainError(
                "illegal_transition",
                "That status change is not allowed.",
                409,
                {"from": locked.status, "to": "published"},
            )
        missing = publish_checks.run(locked, publish_checks.PublishRequest(reviewed_flagged=reviewed_flagged))
        if missing:
            raise DomainError(
                "not_ready_to_publish", "This startup cannot be published yet.", 409, {"missing": missing}
            )
        startups.set_status(locked, StartupStatus.PUBLISHED, actor=user)
        locked.published_at = timezone.now()
        locked.save_with_version(locked.version, update_fields=["published_at"])
        audit.record(
            actor=user,
            action="startup.published",
            target_type="startup",
            target_id=locked.pk,
            data={"industry": locked.industry, "stage": locked.stage},
        )
        events.emit(
            "startup.published",
            {
                "startup_id": str(locked.pk),
                "owner_id": str(locked.owner_id),
                "industry": locked.industry,
                "stage": locked.stage,
            },
            dedupe_key=f"startup-published:{locked.pk}",
        )
        from crowdraise.matching import search_docs

        search_docs.sync(locked.pk)
    return locked


def _display_name(full_name: str) -> str:
    parts = full_name.split()
    if not parts:
        return "Founder"
    return parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0].upper()}."


def get_public_view(user: User, startup_id: Any) -> dict[str, Any]:
    startup = startups.get_for_viewer(user, startup_id)
    owner = startup.owner_id == user.pk
    public = startup.status in PUBLIC_STATUSES and startup.moderation_state == ModerationState.VISIBLE
    if not owner and not public:
        raise DomainError("not_found", "Not found.", 404)
    session = PitchSession.objects.filter(startup=startup).first()
    steps = []
    for key in ps.KEYS:
        answer = (session.answers.get(key) if session else None) or {}
        item: dict[str, Any] = {"key": key, "title": ps.BY_KEY[key].title, "structured": answer.get("structured")}
        if owner:
            item["text"] = answer.get("text", "")
        steps.append(item)
    latest = get_context(startup.pk)
    docs = []
    for kind in KIND_ORDER:
        art = (
            Artifact.objects.filter(
                startup=startup, kind=kind, status="ready", context_version=latest.version if latest else -1
            )
            .order_by("-version")
            .first()
        )
        if art is not None:
            docs.append(
                {
                    "id": str(art.pk),
                    "kind": kind,
                    "version": art.version,
                    "format": art.format,
                    "ai_generated": True,
                    "download_endpoint": f"/api/v1/artifacts/{art.pk}/download",
                    "created_at": art.created_at.isoformat().replace("+00:00", "Z"),
                }
            )
    feas = Artifact.objects.filter(startup=startup, kind="feasibility", status="ready").order_by("-version").first()
    analysis = None
    if feas is not None and feas.content:
        ov = feas.content["overview"]
        analysis = {
            "score": feas.content["computed"]["score"],
            "verdict": feas.content["computed"]["verdict"],
            "highlights": [
                *({"type": "strength", "text": t} for t in ov["strengths"]),
                *({"type": "concern", "text": t} for t in ov["concerns"]),
            ],
            "ai_generated": True,
            "advisory_scope": "information_only",
        }
    return {
        "startup": {
            "id": str(startup.pk), "name": startup.name, "slug": startup.slug, "tagline": startup.tagline, "industry": startup.industry,
            "stage": startup.stage, "status": startup.status, "funding_ask_minor": startup.funding_ask_minor, "currency": startup.currency,
            "equity_offered_pct": None if startup.equity_offered_pct is None else f"{startup.equity_offered_pct:.2f}",
            "published_at": startup.published_at.isoformat().replace("+00:00", "Z") if startup.published_at else None,
            "live_demo_url": startup.live_demo_url,
            "owner": {
                "id": str(startup.owner_id),
                "display_name": _display_name(startup.owner.full_name),
                "full_name": startup.owner.full_name or _display_name(startup.owner.full_name),
                "headline": getattr(getattr(startup.owner, "founderprofile", None), "headline", ""),
                "background": getattr(getattr(startup.owner, "founderprofile", None), "background", ""),
                "skills": list(getattr(getattr(startup.owner, "founderprofile", None), "skills", None) or []),
                "links": dict(getattr(getattr(startup.owner, "founderprofile", None), "links", None) or {}),
            },
        },
        "pitch": {"steps": steps},
        "documents": docs,
        "ai_analysis": analysis,
        "poc_url": startup.live_demo_url,
        "preview": owner and not public,
        "ai_generated": bool(analysis or any(d["ai_generated"] for d in docs)),
    }  # fmt: skip
