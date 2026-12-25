from django.conf import settings
from django.urls import URLPattern, path

from crowdraise.platform import providers


def dev_endpoints_enabled() -> bool:
    """The simulate endpoint exists only with the fake payments provider and outside production (FUND-F02 §7)."""
    return providers.modes().get("payments") == "fake" and (settings.DEBUG or settings.ENV != "production")


def build_urlpatterns() -> list[URLPattern]:
    """The provider webhook always; the fake's simulate endpoint only when `dev_endpoints_enabled()`."""
    from crowdraise.payments.api import views

    webhook = [path("webhooks/payments", views.PaymentWebhookView.as_view(), name="webhook-payments")]
    if not dev_endpoints_enabled():
        return webhook
    return [
        *webhook,
        path(
            "dev/fake-payments/<str:payment_request_id>/simulate",
            views.FakePaymentSimulateView.as_view(),
            name="dev-fake-payments-simulate",
        ),
    ]


urlpatterns = build_urlpatterns()
