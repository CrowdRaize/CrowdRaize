from django.apps import AppConfig


class AdvisoryConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "crowdraise.advisory"

    def ready(self) -> None:
        from crowdraise.advisory import embeddings, events, tasks  # noqa: F401 - events and tasks register themselves

        embeddings.register_provider()
