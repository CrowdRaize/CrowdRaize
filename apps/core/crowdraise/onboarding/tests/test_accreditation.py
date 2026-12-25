# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T66 .. T72 (ONBD-F13): accredited-investor verification."""

import json
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.urls import get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.notifications.models import Notification
from crowdraise.onboarding import eligibility
from crowdraise.onboarding.accreditation import METHODS, service, sign, simulate_webhook
from crowdraise.onboarding.models import AccreditationCheck, AccreditationWebhookEvent, PersonalDetails
from crowdraise.onboarding.tasks import accreditation_expiry
from crowdraise.onboarding.tests.helpers import API, api, code, events_of, logs_and_rows, user_in
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
URL = f"{API}/accreditation"
HOOK = "/api/v1/webhooks/accreditation"


def investor(country="US", state="CA", role=Role.INVESTOR):
    user = user_in(UserStatus.ACTIVE, role, country=country)
    PersonalDetails.objects.create(user=user, state=state)
    return user


def start(client, key="k1", method="income"):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(URL, {"method": method}, format="json", headers=headers)


def post_hook(payload, headers):
    return APIClient().post(HOOK, data=payload, content_type="application/json", **headers)


def deliver(check, outcome="verified", **kw):
    payload, headers = simulate_webhook(check.provider_ref, outcome, **kw)
    return post_hook(payload, headers)


def verified_investor(**kw):
    user = investor(**kw)
    client = api(user)
    start(client)
    deliver(AccreditationCheck.objects.get(investor=user))
    return user, client


def test_onbd_t66_start(fake_accreditation) -> None:
    founder = user_in(UserStatus.ACTIVE, Role.FOUNDER, country="US")
    for method, kwargs in (("get", {}), ("post", {"data": {"method": "income"}, "format": "json"})):
        r = getattr(api(founder), method)(URL, **kwargs)
        assert r.status_code == 403 and code(r) == "forbidden_role"
    outside = api(investor(country="PK", state=""))
    r = start(outside)
    assert r.status_code == 403 and code(r) == "country_not_supported"
    user = investor()
    client = api(user)
    assert client.get(URL).json()["methods"] == list(METHODS)  # the provider's list
    r = start(client, key=None)
    assert r.status_code == 400 and code(r) == "idempotency_key_required"
    first = start(client, key="same")
    assert first.status_code == 201 and first.json()["status"] == "pending"
    replay = start(client, key="same")
    assert replay.json()["id"] == first.json()["id"] and AccreditationCheck.objects.count() == 1
    other = start(client, key="different")
    assert other.status_code == 409 and code(other) == "accreditation_pending"
    ref = fake_accreditation.calls[0]["investor_ref"]
    assert str(uuid.UUID(ref)) == ref and user.email not in ref and user.full_name not in str(fake_accreditation.calls)
    deliver(AccreditationCheck.objects.get())
    current = start(client, key="third")
    assert current.status_code == 409 and code(current) == "accreditation_current"


def test_onbd_t67_webhook_security(caplog) -> None:
    caplog.set_level("DEBUG")
    user = investor()
    start(api(user))
    check = AccreditationCheck.objects.get()
    payload, headers = simulate_webhook(check.provider_ref, "verified")
    bad = {**headers, "HTTP_X_SIGNATURE": "0" * 64}
    r = post_hook(payload, bad)
    assert r.status_code == 401 and code(r) == "invalid_signature"
    tampered = payload.replace(b"verified", b"rejected")
    assert post_hook(tampered, headers).status_code == 401
    for offset in (-301, 301):
        r = deliver(check, timestamp=int(time.time()) + offset)
        assert r.status_code == 400 and code(r) == "stale_webhook"
    assert AccreditationCheck.objects.get().status == "pending"
    payload, headers = simulate_webhook(check.provider_ref, "rejected", event_id="evt_dup")
    payload = json.dumps({**json.loads(payload), "reason": "SECRETREASONTEXT"}).encode()
    headers["HTTP_X_SIGNATURE"] = sign(payload, headers["HTTP_X_TIMESTAMP"])
    first, second = post_hook(payload, headers), post_hook(payload, headers)  # no JWT is needed
    assert first.status_code == second.status_code == 200
    assert len(events_of("accreditation.rejected")) == 1
    assert AccreditationWebhookEvent.objects.filter(event_id="evt_dup").count() == 1
    unknown = post_hook(*simulate_webhook("fake_not_ours", "verified", event_id="evt_unknown"))
    assert unknown.status_code == 200
    assert AccreditationWebhookEvent.objects.get(event_id="evt_unknown").outcome == "unknown_ref"
    assert "SECRETREASONTEXT" not in logs_and_rows(caplog)


def test_onbd_t68_results_verified(set_setting, drain, mailbox, django_capture_on_commit_callbacks) -> None:
    user = investor()
    start(api(user))
    check = AccreditationCheck.objects.get()
    assert deliver(check).status_code == 200
    check.refresh_from_db()
    assert check.status == "verified" and (check.expires_at - check.verified_at).days == 90
    with django_capture_on_commit_callbacks(execute=True):
        drain()
    assert (
        events_of("accreditation.verified")
        and Notification.objects.filter(user=user, type="accreditation.verified").exists()
    )
    assert mailbox.to(user.email)
    again = investor()
    start(api(again), key="k2")
    set_setting("accreditation_valid_days", 30)
    second = AccreditationCheck.objects.get(investor=again)
    deliver(second)
    second.refresh_from_db()
    assert (second.expires_at - second.verified_at).days == 30


def test_onbd_t68_results_rejected_and_ignored(drain) -> None:
    user = investor()
    start(api(user))
    check = AccreditationCheck.objects.get()
    payload, headers = simulate_webhook(check.provider_ref, "rejected", event_id="evt_long")
    payload = json.dumps({**json.loads(payload), "reason": "r" * 500}).encode()
    headers["HTTP_X_SIGNATURE"] = sign(payload, headers["HTTP_X_TIMESTAMP"])
    assert post_hook(payload, headers).status_code == 200
    check.refresh_from_db()
    assert check.status == "rejected" and len(check.rejection_reason) == 300
    drain()
    assert Notification.objects.filter(user=user, type="accreditation.rejected").exists()
    assert deliver(check, "verified").status_code == 200  # a non-pending check is ignored
    check.refresh_from_db()
    assert check.status == "rejected" and events_of("accreditation.verified") == []
    assert AccreditationWebhookEvent.objects.filter(outcome="ignored").count() == 1


@pytest.mark.django_db(transaction=True)
def test_onbd_t68_concurrent_duplicate_webhooks() -> None:
    user = investor()
    start(api(user))
    check = AccreditationCheck.objects.get()
    same = simulate_webhook(check.provider_ref, "verified", event_id="evt_same")
    other = simulate_webhook(check.provider_ref, "verified", event_id="evt_other")

    def go(args):
        try:
            return post_hook(*args).status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(go, [same, same, other, other]))
    assert statuses == [200, 200, 200, 200]
    assert len(events_of("accreditation.verified")) == 1
    assert AccreditationCheck.objects.get().status == "verified"


def test_onbd_t69_status_view() -> None:
    user = investor()
    client = api(user)
    body = client.get(URL).json()
    assert body["status"] == "none" and body["renewable"] is True and body["days_left"] is None
    start(client)
    pending = client.get(URL).json()
    assert pending["status"] == "pending" and pending["redirect_url"] and pending["renewable"] is False
    check = AccreditationCheck.objects.get()
    deliver(check)
    verified = client.get(URL).json()
    assert verified["status"] == "verified" and verified["days_left"] == 90 and verified["renewable"] is False
    assert verified["redirect_url"] is None
    AccreditationCheck.objects.update(expires_at=timezone.now() + timedelta(days=10))
    soon = client.get(URL).json()
    assert soon["status"] == "verified" and soon["days_left"] == 10 and soon["renewable"] is True
    AccreditationCheck.objects.update(expires_at=timezone.now() - timedelta(hours=1))
    expired = client.get(URL).json()  # shown as expired before the task has run
    assert expired["status"] == "expired" and AccreditationCheck.objects.get().status == "verified"
    rejected_user = investor()
    rejected_client = api(rejected_user)
    start(rejected_client)
    deliver(AccreditationCheck.objects.get(investor=rejected_user), "rejected")
    shown = rejected_client.get(URL).json()
    assert shown["status"] == "rejected" and shown["reason"] and shown["renewable"] is True
    assert code(api(user_in(UserStatus.ACTIVE, Role.FOUNDER)).get(URL)) == "forbidden_role"


def test_onbd_t70_require_accreditation() -> None:
    user = investor()
    for state in ("none", "pending", "rejected", "expired"):
        AccreditationCheck.objects.filter(investor=user).delete()
        if state == "pending":
            start(api(user), key=f"k-{state}")
        elif state in ("rejected", "expired"):
            start(api(user), key=f"k-{state}")
            check = AccreditationCheck.objects.get(investor=user)
            deliver(check, "rejected" if state == "rejected" else "verified")
            if state == "expired":
                AccreditationCheck.objects.update(expires_at=timezone.now() - timedelta(days=1))
        with pytest.raises(DomainError) as raised:
            eligibility.require_accreditation_check(user)
        assert raised.value.code == "accreditation_required" and raised.value.status == 403
        assert raised.value.details["status"] == state
    AccreditationCheck.objects.filter(investor=user).delete()
    start(api(user), key="current")
    deliver(AccreditationCheck.objects.get(investor=user))
    eligibility.require_accreditation_check(user)  # current: passes
    AccreditationCheck.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    with pytest.raises(DomainError):
        eligibility.require_accreditation_check(user)  # an expired check blocks again
    for role in (Role.FOUNDER, Role.ENGINEER):
        eligibility.require_accreditation_check(user_in(UserStatus.ACTIVE, role))


def test_onbd_t70_only_the_webhook_can_verify() -> None:
    root = Path(__file__).resolve().parents[1]
    assigns = re.compile(r"\.status\s*(,\s*[\w.]+)*\s*=\s*.*Status\.VERIFIED|status\s*=\s*[\"']verified[\"']")
    hits = set()
    for path in root.rglob("*.py"):
        if "tests" in path.parts or "migrations" in path.parts or path.name == "seeds.py":
            continue
        if any(assigns.search(line) for line in path.read_text().splitlines()):
            hits.add(path.name)
    assert hits == {"service.py"}, hits  # the webhook handler is the only place a check becomes verified
    names = [str(p.pattern) for p in get_resolver().url_patterns]
    accreditation_routes = [n for n in re.findall(r"[\w/<>:-]*accredit[\w/<>:-]*", " ".join(names))]
    assert len(accreditation_routes) <= 3  # the endpoint, the webhook and the API include: no admin route
    admin = api(AdminFactory(permissions=["kyc"]))
    assert (
        code(admin.post(URL, {"method": "income"}, format="json", headers={"Idempotency-Key": "a"})) == "forbidden_role"
    )
    assert APIClient().post(HOOK, data=b"{}", content_type="application/json").status_code == 401


def test_onbd_t71_expiry_task_and_renewal() -> None:
    user, client = verified_investor()
    check = AccreditationCheck.objects.get()
    AccreditationCheck.objects.update(expires_at=timezone.now() + timedelta(days=10))
    assert service.run_expiry() == {"reminded": 1, "expired": 0}
    assert service.run_expiry() == {"reminded": 0, "expired": 0}  # not repeated
    assert len(events_of("accreditation.expiring")) == 1
    AccreditationCheck.objects.update(expires_at=timezone.now() - timedelta(hours=1))
    assert accreditation_expiry.apply().result == {"reminded": 0, "expired": 1}
    check.refresh_from_db()
    assert check.status == "expired" and len(events_of("accreditation.expired")) == 1
    assert client.get("/api/v1/auth/me").json()["accreditation_status"] == "expired"
    renewal = start(client, key="renew")
    assert renewal.status_code == 201
    new = AccreditationCheck.objects.get(pk=renewal.json()["id"])
    assert new.status == "pending" and AccreditationCheck.objects.filter(investor=user).count() == 2
    deliver(new)
    assert client.get("/api/v1/auth/me").json()["accreditation_status"] == "verified"
    eligibility.require_accreditation_check(user)


def test_onbd_t72_me_extension_and_no_financial_data(caplog) -> None:
    caplog.set_level("DEBUG")
    user, client = verified_investor()
    me = client.get("/api/v1/auth/me").json()
    assert me["accreditation_status"] == "verified"
    for role in (Role.FOUNDER, Role.ENGINEER):
        assert "accreditation_status" not in api(user_in(UserStatus.ACTIVE, role)).get("/api/v1/auth/me").json()
    blob = logs_and_rows(caplog)
    for forbidden in ("net_worth_amount", "annual_income", "letter_text", "ssn", user.email):
        assert forbidden not in blob
    assert AuditLog.objects.filter(action="accreditation.result").exists()
    columns = {f.name for f in AccreditationCheck._meta.get_fields()}
    assert not {"income", "net_worth", "amount", "document_text"} & columns
