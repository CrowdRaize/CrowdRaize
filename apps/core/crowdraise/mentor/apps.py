from django.apps import AppConfig


class MentorConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "crowdraise.mentor"

    def ready(self) -> None:
        from crowdraise.advisory import rag
        from crowdraise.mentor import events, kb  # noqa: F401 - events registers its handler on import

        rag.register_kb_source_lister(kb.index_sources)  # `reindex_rag --kb` re-sends every document
