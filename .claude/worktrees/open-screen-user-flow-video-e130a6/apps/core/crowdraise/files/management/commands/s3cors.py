from typing import Any

from django.core.management.base import BaseCommand, CommandError

from crowdraise.files import s3_cors


class Command(BaseCommand):
    help = "Apply the browser-upload CORS rules to the S3 bucket (origins from CORS_ALLOWED_ORIGINS)."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            result = s3_cors.apply()
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        if result == "applied":
            self.stdout.write("Bucket CORS applied.")
        else:
            self.stdout.write(
                "This S3 server has no bucket-CORS API. For MinIO the origins come from MINIO_API_CORS_ALLOW_ORIGIN "
                "(set in infra/docker-compose.yml); nothing to do."
            )
