from django.apps import AppConfig


class DisputesConfig(AppConfig):
    name = "crowdraise.disputes"

    def ready(self) -> None:
        from crowdraise.contracts.transitions import register_open_dispute_check
        from crowdraise.files import storage

        from . import has_open_contract_dispute, permissions, registry, services

        registry.register_subject("contract", resolve=services.resolve_contract)
        register_open_dispute_check(lambda contract: has_open_contract_dispute(contract.pk))
        storage.register_access_rule("other", permissions.can_read)
