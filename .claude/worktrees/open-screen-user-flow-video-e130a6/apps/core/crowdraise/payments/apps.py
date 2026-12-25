from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    name = "crowdraise.payments"
    label = "payments"
    verbose_name = "Payments"

    def ready(self) -> None:
        from crowdraise.payments.fake import FakePaymentProvider
        from crowdraise.payments.interface import PaymentProvider
        from crowdraise.platform import providers

        providers.register("payments", interface=PaymentProvider, real=None, fake=FakePaymentProvider, timeout_s=15)
