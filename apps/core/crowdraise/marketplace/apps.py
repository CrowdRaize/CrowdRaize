from django.apps import AppConfig


class MarketplaceConfig(AppConfig):
    name = "crowdraise.marketplace"
    label = "marketplace"
    verbose_name = "Agent marketplace"

    def ready(self) -> None:
        from crowdraise import disputes
        from crowdraise.files import storage
        from crowdraise.funding import refunds as contract_refunds
        from crowdraise.funding import retries
        from crowdraise.payments.webhooks import register_kind
        from crowdraise.poc import quotas

        from . import buying, constants, credits, decisions, refunds, review, seller_payouts, services

        # MKT-F01: buyers may see the sample images of a listing on sale; packages stay private to the seller.
        storage.register_access_rule(constants.IMAGE_KIND, services.sample_image_on_sale)
        # MKT-F02: reviewers see the sample images of every submitted listing.
        storage.register_access_rule(constants.IMAGE_KIND, review.reviewer_can_see_image)
        # MKT-F04: a verified payment is what gives access.
        register_kind(constants.PAYMENT_KIND, buying.handle_payment)
        # MKT-F06: credits, and the PoC features they pay for when charging is on.
        register_kind(constants.CREDIT_KIND, credits.handle_payment)
        quotas.register_credit_spender(credits.spend_poc, credits.refund_poc)
        # MKT-F09: the Admin retry of a failed transfer to a seller.
        retries.register_executor("transfer", seller_payouts.retry, ref_types=(constants.REF_PAYOUT,))
        retries.register_error_reader(constants.REF_PAYOUT, seller_payouts.last_error)
        retries.register_amount_reader(constants.REF_PAYOUT, seller_payouts.retry_amount)
        # MKT-F10: refunds to buyers, their late webhooks and their Admin retry.
        contract_refunds.register_refund_owner(refunds.handle_refund_event)
        retries.register_executor("refund", refunds.retry, ref_types=(constants.REF_REFUND,))
        retries.register_error_reader(constants.REF_REFUND, refunds.last_error)
        retries.register_amount_reader(constants.REF_REFUND, refunds.retry_amount)
        # MKT-F13: a buyer can dispute a purchase.
        disputes.register_subject(decisions.SUBJECT, resolve=decisions.resolve, freeze=decisions.freeze)
