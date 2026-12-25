from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class JobsConfig(AppConfig):
    name = "crowdraise.jobs"
    label = "jobs"
    verbose_name = "Background jobs"

    def ready(self) -> None:
        # Job functions register with @jobs.register in each app's `jobs.py`.
        autodiscover_modules("jobs")
