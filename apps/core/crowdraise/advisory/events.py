"""ADVS event handlers. They only queue work; all are idempotent."""

from crowdraise.advisory import rag, sources
from crowdraise.events import registry
from crowdraise.events.models import OutboxEvent
from crowdraise.startups import services as startups
from crowdraise.startups.models import Artifact


def index_context(startup_id: str, version: int | None = None, *, force: bool = False) -> bool:
    ctx = startups.get_context(startup_id, version)
    if ctx is None:
        return False
    rag.index_source(
        startup=ctx.startup,
        source_type="context",
        source_id=ctx.pk,
        version=ctx.version,
        title=sources.context_title(ctx),
        text=sources.context_text(ctx),
        source_key="context",
        force=force,
    )
    return True


def index_artifact(artifact: Artifact, *, force: bool = False) -> None:
    rag.index_source(
        startup=artifact.startup,
        source_type="artifact",
        source_id=artifact.pk,
        version=artifact.version,
        title=sources.artifact_title(artifact),
        text=sources.artifact_text(artifact),
        source_key=f"artifact:{artifact.kind}",
        force=force,
    )


@registry.subscribe("context.versioned")
def on_context_versioned(event: OutboxEvent) -> None:
    index_context(event.payload["startup_id"], event.payload.get("version"))


@registry.subscribe("artifact.ready")
def on_artifact_ready(event: OutboxEvent) -> None:
    artifact = Artifact.objects.filter(pk=event.payload["artifact_id"]).select_related("startup").first()
    if artifact is not None and artifact.status == Artifact.Status.READY:
        index_artifact(artifact)
