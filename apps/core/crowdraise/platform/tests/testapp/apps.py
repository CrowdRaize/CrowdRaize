from django.apps import AppConfig


class PlatformTestAppConfig(AppConfig):
    """Test-only models; installed only when settings.TEST_MODELS is true."""

    name = "crowdraise.platform.tests.testapp"
    label = "platform_testapp"

    def ready(self) -> None:
        from crowdraise.platform.tests.testapp import providers  # noqa: F401  (registers the demo `echo` provider)
