from django.apps import AppConfig


class DealsConfig(AppConfig):
    name = "crowdraise.deals"
    label = "deals"
    verbose_name = "Deals and negotiation"

    def ready(self) -> None:
        from crowdraise import advisory, matching
        from crowdraise.deals import messages, services
        from crowdraise.platform import rt

        matching.register_engagement_provider(services.engagement_states)
        advisory.register_access_rule(services.has_deal)
        rt.register_authorizer("room", messages.authorize_room)

        from crowdraise.deals import deadlock

        deadlock.register()

        from crowdraise.deals import termsheet

        termsheet.register()

        from crowdraise.deals import summary

        summary.register()

        from crowdraise.deals import review

        review.register()

        from crowdraise.platform.ai_client import FAKE_STRUCTURED_DEFAULTS

        def fake_agent(_request: dict[str, object]) -> dict[str, object]:
            return {
                "analysis": "The terms are still open. This is information only, not investment advice.",
                "flags": [],
                "suggestion": {
                    "text": "Thanks for the update. Could we go through the open terms together?",
                    "rationale": "Moves the open terms forward.",
                },
            }

        FAKE_STRUCTURED_DEFAULTS["deal_agent"] = fake_agent
