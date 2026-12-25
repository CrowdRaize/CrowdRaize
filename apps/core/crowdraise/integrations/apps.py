from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    name = "crowdraise.integrations"
    label = "integrations"
    verbose_name = "Integrations"

    def ready(self) -> None:
        from crowdraise.integrations import mcp, providers

        providers.register_providers()
        mcp.register_providers()

        from crowdraise.dashboards import hooks
        from crowdraise.integrations import health, progress
        from crowdraise.platform import rt

        hooks.register_indicator_provider(health.indicator_for_startups)
        rt.register_authorizer("progress", progress.authorize_channel)
