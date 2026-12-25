from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class EventsConfig(AppConfig):
    name = "crowdraise.events"
    label = "events"
    verbose_name = "Domain events"

    def ready(self) -> None:
        # Handlers register themselves with @events.subscribe in each app's `events.py`.
        autodiscover_modules("events")
