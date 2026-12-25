from django.apps import AppConfig


class OnboardingConfig(AppConfig):
    name = "crowdraise.onboarding"
    label = "onboarding"
    verbose_name = "Onboarding and verification"

    def ready(self) -> None:
        from crowdraise.auth import next_step
        from crowdraise.onboarding import wizard

        # AUTH's own resolver (priority 0) answers `verify_email` and `suspended` first; ours covers the rest.
        next_step.register_next_step_resolver(wizard.resolve_next_step)

        from crowdraise.onboarding import jobs  # noqa: F401  (registers the CV extraction job)

        self._register_providers()
        self._register_file_rules()
        self._register_ai_defaults()

    @staticmethod
    def _register_file_rules() -> None:
        """KYC admins may read the ID images of a verification case, through the audited admin endpoint only."""
        from django.db.models import Q

        from crowdraise.accounts.models import User
        from crowdraise.auth.models import effective_permissions
        from crowdraise.auth.permissions import admin_profile_of
        from crowdraise.files import storage
        from crowdraise.files.models import Document
        from crowdraise.onboarding.models import VerificationCase

        def kyc_admin_can_read(user: User, document: Document) -> bool:
            profile = admin_profile_of(user)
            if profile is None or "kyc" not in effective_permissions(profile):
                return False
            ident = str(document.pk)
            return VerificationCase.objects.filter(
                Q(documents__contains={document.kind: ident}) | Q(superseded_documents__contains=[ident])
            ).exists()

        for kind in ("id_front", "id_back", "selfie"):
            storage.register_access_rule(kind, kyc_admin_can_read)

    @staticmethod
    def _register_providers() -> None:
        from crowdraise.auth import me
        from crowdraise.onboarding.accreditation import AccreditationProvider, FakeAccreditationProvider, service
        from crowdraise.onboarding.identity import FakeIdentityCheck, IdentityCheckProvider
        from crowdraise.platform import providers

        providers.register("identity_check", interface=IdentityCheckProvider, real=None, fake=FakeIdentityCheck)
        providers.register(
            "accreditation", interface=AccreditationProvider, real=None, fake=FakeAccreditationProvider, timeout_s=10.0
        )
        me.register_me_extension(service.me_extension)

    @staticmethod
    def _register_ai_defaults() -> None:
        """Unscripted fake AI calls for the suggestion tasks answer with the schema's example (dev and tests)."""
        import json
        from pathlib import Path

        from django.conf import settings

        from crowdraise.platform.ai_client import FAKE_STRUCTURED_DEFAULTS

        def example(request: dict[str, object]) -> dict[str, object] | None:
            role = str(request.get("input", {}).get("role", ""))  # type: ignore[attr-defined]
            path = Path(settings.SCHEMAS_DIR) / "ai" / f"profile_suggestion.{role}.v1.json"
            if not path.is_file():
                return None
            result: dict[str, object] = json.loads(path.read_text())["examples"][0]
            return result

        for task in ("onboarding_extract", "onboarding_cv_map"):
            FAKE_STRUCTURED_DEFAULTS[task] = example
