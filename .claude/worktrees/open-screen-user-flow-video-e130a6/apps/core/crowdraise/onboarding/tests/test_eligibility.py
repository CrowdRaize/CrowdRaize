# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T60, T61 (ONBD-F08): US eligibility guard."""

import json

import pytest
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from crowdraise.accounts.models import UserStatus
from crowdraise.auth.permissions import IsActiveUser
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.onboarding import eligibility
from crowdraise.onboarding.models import PersonalDetails
from crowdraise.onboarding.tests.helpers import API, api, user_in
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db


def person(country, state="", status=UserStatus.ACTIVE):
    user = user_in(status, country=country)
    PersonalDetails.objects.create(user=user, state=state)
    return user


@pytest.mark.parametrize(
    ("country", "state", "reason"),
    [
        (None, "", "country_required"),
        ("PK", "", "country_not_supported"),
        ("US", "", "state_required"),
        ("US", "CA", None),
    ],
)
def test_onbd_t60_matrix(country, state, reason) -> None:
    result = eligibility.check(person(country, state))
    assert result.reason == reason and result.eligible is (reason is None)
    if reason == "country_not_supported":
        with pytest.raises(DomainError) as raised:
            eligibility.assert_financial_eligible(person(country, state))
        assert raised.value.details["country"] == "PK" and raised.value.status == 403


def test_onbd_t60_admin_exempt_and_env_countries(settings) -> None:
    assert eligibility.check(AdminFactory()).eligible is True
    settings.FINANCIAL_SUPPORTED_COUNTRIES = ("US", "CA")
    assert eligibility.check(person("CA")).eligible is True  # no state needed outside the US
    assert eligibility.check(person("US")).reason == "state_required"
    assert eligibility.check(person("PK")).reason == "country_not_supported"


class Dummy(APIView):
    permission_classes = [IsActiveUser, eligibility.require_financial_eligibility]

    def get(self, request):
        return Response({"ok": True})


def call_dummy(user):
    request = APIRequestFactory().get("/dummy")
    force_authenticate(request, user=user)
    return Dummy.as_view()(request)


@pytest.mark.parametrize(
    ("country", "state", "reason"),
    [(None, "", "country_required"), ("PK", "", "country_not_supported"), ("US", "", "state_required")],
)
def test_onbd_t61_permission_class_raises_specific_codes(country, state, reason) -> None:
    user = person(country, state)
    response = call_dummy(user)
    response.render()
    body = json.loads(response.content)["error"]
    assert response.status_code == 403 and body["code"] == reason and body["code"] != "forbidden"
    assert body["details"]["supported_countries"] == ["US"]
    assert issubclass(eligibility.require_financial_eligibility, BasePermission)


def test_onbd_t61_endpoint_mirrors_and_takes_effect_at_once(django_assert_max_num_queries) -> None:
    user = person("US", "")
    client = api(user)
    body = client.get(f"{API}/eligibility").json()
    assert body["eligible"] is False and body["reason"] == "state_required"
    assert body["message"] == eligibility.MESSAGES["state_required"] and body["supported_countries"] == ["US"]
    assert client.patch(f"{API}/profile", {"state": "CA"}, format="json").status_code == 200
    after = client.get(f"{API}/eligibility").json()
    assert after["eligible"] is True and after["reason"] is None and after["message"] is None
    with django_assert_max_num_queries(1):
        eligibility.check(user)  # the user is already loaded: only the state lookup
    assert call_dummy(user).status_code == 200
    assert (
        api(user_in(UserStatus.PENDING_ONBOARDING)).get(f"{API}/eligibility").status_code == 200
    )  # shown in onboarding
