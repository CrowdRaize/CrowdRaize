from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    name = "crowdraise.notifications"
    label = "notifications"
    verbose_name = "Notifications"

    def ready(self) -> None:
        from crowdraise.notifications import handlers, providers_email, providers_push  # noqa: F401 - registers handlers

        providers_email.register_provider()
        providers_push.register_provider()
