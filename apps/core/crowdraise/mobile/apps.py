from django.apps import AppConfig


class MobileConfig(AppConfig):
    name = "crowdraise.mobile"
    label = "mobile"

    def ready(self) -> None:
        from crowdraise import notifications
        from crowdraise.mobile import devices

        notifications.register_push_targets(devices.push_tokens, on_unregistered=devices.forget_tokens)
