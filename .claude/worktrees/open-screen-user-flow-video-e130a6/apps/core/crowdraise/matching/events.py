"""MATCH-F02 event handlers: enqueue async recompute on preference or startup changes."""

from crowdraise import events
from crowdraise.accounts.models import Role, User
from crowdraise.events.models import OutboxEvent

from . import search_docs
from .models import MatchScore
from .scoring import StartupFacts, startup_hash
from .services import scorable_startups
from .tasks import recompute_investor, recompute_startup


@events.subscribe("profile.preferences_changed")
def on_preferences_changed(event: OutboxEvent) -> None:
    user_id = event.payload.get("user_id")
    if not user_id:
        return
    if User.objects.filter(pk=user_id, role=Role.INVESTOR).exists():
        recompute_investor.delay(str(user_id))


@events.subscribe("startup.published")
def on_startup_published(event: OutboxEvent) -> None:
    startup_id = event.payload.get("startup_id")
    if not startup_id:
        return
    search_docs.sync(startup_id)
    recompute_startup.delay(str(startup_id), "published")


def _on_startup_changed(event: OutboxEvent) -> None:
    startup_id = event.payload.get("startup_id")
    if not startup_id:
        return
    startup = scorable_startups().filter(pk=startup_id).first()
    if startup is None:
        return
    search_docs.sync(startup_id)
    cur_hash = startup_hash(StartupFacts.from_startup(startup))
    has_stale = MatchScore.objects.filter(startup_id=startup_id).exclude(startup_hash=cur_hash).exists()
    has_any = MatchScore.objects.filter(startup_id=startup_id).exists()
    if has_stale or not has_any:
        recompute_startup.delay(str(startup_id), "edited")


@events.subscribe("context.versioned")
def on_context_versioned(event: OutboxEvent) -> None:
    _on_startup_changed(event)


@events.subscribe("startup.updated")
def on_startup_updated(event: OutboxEvent) -> None:
    _on_startup_changed(event)
