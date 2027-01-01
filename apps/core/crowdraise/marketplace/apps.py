from django.apps import AppConfig


class MarketplaceConfig(AppConfig):
    name = "crowdraise.marketplace"
    label = "marketplace"
    verbose_name = "Agent marketplace"

    def ready(self) -> None:
        from crowdraise.files import storage
        from crowdraise.payments.webhooks import register_kind
        from crowdraise.poc import quotas

        from . import buying, constants, credits, review, services

        # MKT-F01: buyers may see the sample images of a listing on sale; packages stay private to the seller.
        storage.register_access_rule(constants.IMAGE_KIND, services.sample_image_on_sale)
        # MKT-F02: reviewers see the sample images of every submitted listing.
        storage.register_access_rule(constants.IMAGE_KIND, review.reviewer_can_see_image)
        # MKT-F04: a verified payment is what gives access.
        register_kind(constants.PAYMENT_KIND, buying.handle_payment)
        # MKT-F06: credits, and the PoC features they pay for when charging is on.
        register_kind(constants.CREDIT_KIND, credits.handle_payment)
        quotas.register_credit_spender(credits.spend_poc, credits.refund_poc)
