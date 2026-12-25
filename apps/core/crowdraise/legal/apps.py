from django.apps import AppConfig


class LegalConfig(AppConfig):
    name = "crowdraise.legal"

    def ready(self) -> None:
        from crowdraise.files import storage
        from crowdraise.legal.documents import can_read

        storage.register_access_rule("contract_pdf", can_read)
        storage.register_access_rule("signed_contract", can_read)
