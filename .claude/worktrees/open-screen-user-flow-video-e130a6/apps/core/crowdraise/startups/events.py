from crowdraise.events import registry
from crowdraise.events.models import OutboxEvent
from crowdraise.startups import context
from crowdraise.startups.models import PitchSession, Startup

CONTEXT_FIELDS = {"name", "tagline", "industry", "stage", "funding_ask_minor", "equity_offered_pct"}


def _refresh(startup_id: str) -> None:
    startup = Startup.objects.filter(pk=startup_id).select_related("owner").first()
    session = PitchSession.objects.filter(startup_id=startup_id, completed_at__isnull=False).first()
    if startup is not None and session is not None:
        context.ensure_version(startup, session=session)


@registry.subscribe("pitch.completed")
def on_pitch_completed(event: OutboxEvent) -> None:
    _refresh(event.payload["startup_id"])
    # Handoff: project context -> feasibility report -> deck, proposal, summary (PITCH-F04).
    # POC generation subscribes to the same event in crowdraise.poc.events.
    from crowdraise.startups.artifacts import service as artifact_service

    artifact_service.auto_generate_on_pitch_completed(event.payload["startup_id"])


@registry.subscribe("pitch.answer_edited")
def on_answer_edited(event: OutboxEvent) -> None:
    _refresh(event.payload["startup_id"])


@registry.subscribe("startup.updated")
def on_startup_updated(event: OutboxEvent) -> None:
    if CONTEXT_FIELDS & set(event.payload.get("changed_fields", [])):
        _refresh(event.payload["startup_id"])


@registry.subscribe("contract.state_changed")
def on_contract_state_changed(event: OutboxEvent) -> None:
    import structlog

    from crowdraise.startups import issuer

    startup_id = event.payload.get("startup_id")
    if not startup_id:
        structlog.get_logger().warning("form_d.payload_missing")
        return
    if str(event.payload.get("to", "")).upper() in issuer.FIRST_SALE_STATES:
        issuer.start_clock(str(startup_id))


@registry.subscribe("job.failed")
def on_job_failed(event: OutboxEvent) -> None:
    if event.payload.get("kind") == "pitch.artifact":
        from crowdraise.startups.artifacts import service

        service.on_job_failed(event.payload["job_id"])
