from django.apps import AppConfig


class ContractsConfig(AppConfig):
    name = "crowdraise.contracts"
    label = "contracts"
    verbose_name = "Contracts"

    def ready(self) -> None:
        from crowdraise.contracts import constants as c
        from crowdraise.contracts import cooling_off, holds, selectors, transitions
        from crowdraise.platform import rt

        rt.register_authorizer("contract", selectors.authorize_contract_channel)
        cooling_off.register()
        transitions.register_enter_hook(c.COMPLETED, holds.clear_terminal_holds)
        transitions.register_enter_hook(c.TERMINATED, holds.clear_terminal_holds)
