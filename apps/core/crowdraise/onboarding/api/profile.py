"""Profile, wizard and preferences endpoints (ONBD-F01, F02, F05)."""

from typing import Any, cast

from drf_spectacular.utils import OpenApiExample, PolymorphicProxySerializer
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.next_step import resolve_next_step
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.onboarding import profiles, roles, wizard
from crowdraise.onboarding.api import serializers as s
from crowdraise.onboarding.api.docs import schema
from crowdraise.platform.errors import DomainError

ONBOARDEE = HasRole(Role.FOUNDER, Role.INVESTOR, Role.ENGINEER)


class OnboardingView(APIView):
    """Founders, investors and engineers in any account status (the access gate lets `/onboarding/` through)."""

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), ONBOARDEE()]


PROFILE_RESPONSE = PolymorphicProxySerializer(
    component_name="OnboardingProfile",
    serializers=[s.FounderProfileResponse, s.InvestorProfileResponse, s.EngineerProfileResponse],
    resource_type_field_name="role",
)
PROFILE_BODY = PolymorphicProxySerializer(
    component_name="OnboardingProfileUpdate",
    serializers=[s.FounderFields, s.InvestorFields, s.EngineerFields],
    resource_type_field_name=None,
)
PATCH_EXAMPLES = [
    OpenApiExample(
        "validation_error",
        value={
            "error": {
                "code": "validation_error",
                "message": "Invalid input.",
                "details": {"fields": {"skills": ["Add up to 30 skills."]}},
            }
        },
        response_only=True,
        status_codes=["400"],
    ),
    OpenApiExample(
        "under_age",
        value={
            "error": {
                "code": "validation_error",
                "message": "Invalid input.",
                "details": {
                    "fields": {"date_of_birth": ["You must be at least 18 to use CrowdRaise."]},
                    "codes": {"date_of_birth": "under_age"},
                },
            }
        },
        response_only=True,
        status_codes=["400"],
    ),
]


def profile_body(view: profiles.ProfileView) -> dict[str, Any]:
    return {
        "role": view.role,
        "profile": view.profile,
        "completeness_pct": view.completeness_pct,
        "missing_fields": view.missing_fields,
    }


class ProfileView(OnboardingView):
    @schema(responses=PROFILE_RESPONSE, operation_id="onboarding_profile_get")
    def get(self, request: Request) -> Response:
        return Response(profile_body(profiles.get_profile(cast("User", request.user))))

    @schema(
        request=PROFILE_BODY,
        responses=PROFILE_RESPONSE,
        examples=PATCH_EXAMPLES,
        operation_id="onboarding_profile_patch",
    )
    def patch(self, request: Request) -> Response:
        user = cast("User", request.user)
        if not isinstance(request.data, dict):
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"non_field_errors": ["Send an object."]}}
            )
        return Response(profile_body(profiles.update_profile(user, dict(request.data), actor=user)))


class PublicFounderProfileView(APIView):
    """Public founder profile + listed marketplace startups for authenticated active users."""

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.FOUNDER, Role.INVESTOR, Role.ENGINEER, Role.ADMIN)()]

    @schema(responses=dict, operation_id="public_founder_profile_get")
    def get(self, request: Request, user_id: str) -> Response:
        return Response(profiles.get_public_founder_profile(cast("User", request.user), user_id))


def state_body(user: User, state: wizard.WizardState) -> dict[str, Any]:
    return {
        "steps": state.steps,
        "current_step": state.current_step,
        "progress_pct": state.progress_pct,
        "next_step": resolve_next_step(user),
    }


STEP_ERRORS = [
    OpenApiExample(
        "step_incomplete",
        value={
            "error": {
                "code": "step_incomplete",
                "message": "Complete the highlighted fields to continue.",
                "details": {"missing": ["headline", "skills"]},
            }
        },
        response_only=True,
        status_codes=["400"],
    ),
    OpenApiExample(
        "step_not_manual",
        value={
            "error": {
                "code": "step_not_manual",
                "message": "Identity is completed by submitting your documents.",
                "details": {},
            }
        },
        response_only=True,
        status_codes=["400"],
    ),
    OpenApiExample(
        "step_not_skippable",
        value={"error": {"code": "step_not_skippable", "message": "This step can't be skipped.", "details": {}}},
        response_only=True,
        status_codes=["400"],
    ),
]


class RoleStepView(APIView):
    """The first onboarding question; open to people who have not chosen a role yet."""

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.UNASSIGNED, Role.FOUNDER, Role.INVESTOR, Role.ENGINEER)()]

    @schema(responses=s.RoleOptionsSerializer, operation_id="onboarding_role_options")
    def get(self, request: Request) -> Response:
        return Response(roles.options(cast("User", request.user)))

    @schema(
        request=s.ChooseRoleSerializer,
        responses=s.WizardStateSerializer,
        examples=[
            OpenApiExample(
                "role_already_chosen",
                value={
                    "error": {
                        "code": "role_already_chosen",
                        "message": "You have already chosen how you will use CrowdRaise.",
                        "details": {},
                    }
                },
                response_only=True,
                status_codes=["409"],
            )
        ],
        operation_id="onboarding_role_choose",
    )
    def post(self, request: Request) -> Response:
        user = cast("User", request.user)
        body = s.ChooseRoleSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(state_body(user, roles.choose_role(user, body.validated_data["role"])))


class WizardStateView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.UNASSIGNED, Role.FOUNDER, Role.INVESTOR, Role.ENGINEER)()]

    @schema(responses=s.WizardStateSerializer, operation_id="onboarding_state")
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        return Response(state_body(user, wizard.state(user)))


class CompleteStepView(OnboardingView):
    @schema(
        request=None, responses=s.WizardStateSerializer, examples=STEP_ERRORS, operation_id="onboarding_step_complete"
    )
    def post(self, request: Request, key: str) -> Response:
        user = cast("User", request.user)
        return Response(state_body(user, wizard.complete_step(user, key, actor=user)))


class SkipCvView(OnboardingView):
    @schema(
        request=None, responses=s.WizardStateSerializer, examples=STEP_ERRORS, operation_id="onboarding_step_skip_cv"
    )
    def post(self, request: Request) -> Response:
        user = cast("User", request.user)
        return Response(state_body(user, wizard.skip_step(user, "cv", actor=user)))


class PreferencesView(APIView):
    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), HasRole(Role.INVESTOR)()]

    @schema(responses=s.PreferencesSerializer, operation_id="onboarding_preferences")
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        prefs = profiles.get_investor_preferences(user)
        if prefs is None:
            body: dict[str, Any] = {
                "industries": [],
                "stages": [],
                "ticket_min_minor": None,
                "ticket_max_minor": None,
                "currency": "USD",
                "risk_appetite": None,
                "updated_at": None,
            }
        else:
            body = {
                "industries": list(prefs.industries),
                "stages": list(prefs.stages),
                "ticket_min_minor": prefs.ticket_min_minor,
                "ticket_max_minor": prefs.ticket_max_minor,
                "currency": prefs.currency,
                "risk_appetite": prefs.risk_appetite,
                "updated_at": prefs.updated_at,
            }
        return Response(s.PreferencesSerializer(body).data)
