from django.apps import AppConfig


class MarketplaceConfig(AppConfig):
    name = "crowdraise.marketplace"
    label = "marketplace"
    verbose_name = "Agent marketplace"

    def ready(self) -> None:
        from crowdraise.files import storage
        from crowdraise.payments.webhooks import register_kind

        from . import buying, constants, review, services

        # MKT-F01: buyers may see the sample images of a listing on sale; packages stay private to the seller.
        storage.register_access_rule(constants.IMAGE_KIND, services.sample_image_on_sale)
        # MKT-F02: reviewers see the sample images of every submitted listing.
        storage.register_access_rule(constants.IMAGE_KIND, review.reviewer_can_see_image)
        # MKT-F04: a verified payment is what gives access.
        register_kind(constants.PAYMENT_KIND, buying.handle_payment)
