from django.apps import AppConfig


class PlatformConfig(AppConfig):
    name = "crowdraise.platform"
    label = "platform"
    verbose_name = "CrowdRaise platform"

    def ready(self) -> None:
        from crowdraise.platform import ai_budget, ai_client, checks  # noqa: F401 - checks registers the system check

        ai_client.register_provider()
        ai_budget.register()
        ai_budget.register_setting_validator()
