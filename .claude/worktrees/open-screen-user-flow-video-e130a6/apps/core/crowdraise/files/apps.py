from django.apps import AppConfig


class FilesConfig(AppConfig):
    name = "crowdraise.files"
    label = "files"
    verbose_name = "File storage"

    def ready(self) -> None:
        from crowdraise.files import scanners

        scanners.register_provider()
