# mypy: ignore-errors
"""MATCH-F02 tests: persistence, async recompute, notifications, reconcile (MATCH-T18 .. MATCH-T34)."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import OperationalError, transaction
from django.utils import timezone

from config.celery import app as celery_app
from crowdraise import events
from crowdraise.accounts.models import Role, UserStatus
from crowdraise.audit.pii import assert_no_pii
from crowdraise.events.models import OutboxEvent
from crowdraise.matching import services, tasks
from crowdraise.matching.constants import MATCH_DISCLAIMER, MATCH_WEIGHTS_VERSION
from crowdraise.matching.models import MatchScore
from crowdraise.onboarding import profiles
from crowdraise.startups.models import ModerationState, StartupStatus

from .conftest import assert_no_forbidden_wording
from .factories import make_investor, make_user


@pytest.fixture
def eager_celery():
    old = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    try:
        yield
    finally:
        celery_app.conf.task_always_eager = old


@pytest.mark.django_db(transaction=True)
def test_match_t18_publish_scores_active_investors(investor, startup, drain, eager_celery):
    inv1 = investor()
    inv2 = investor({"risk_appetite": "high"})
    inv3 = investor(None)
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=10_000_000)

    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()

    rows = MatchScore.objects.filter(startup=s)
    assert rows.count() == 3
    scores = {r.investor_id: r for r in rows}
    assert scores[inv1.pk].score == 90
    assert scores[inv2.pk].score == 100
    assert scores[inv3.pk].score == 50
    for r in rows:
        assert r.weights_version == MATCH_WEIGHTS_VERSION
        assert len(r.prefs_hash) == 64
        assert len(r.startup_hash) == 64


@pytest.mark.django_db
def test_match_t19_only_published_visible_scored(investor, startup):
    inv = investor()
    s_draft = startup(status=StartupStatus.DRAFT)
    s_ready = startup(status=StartupStatus.READY)
    s_hidden = startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.HIDDEN)
    s_removed = startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.REMOVED)
    s_ok = startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.VISIBLE)

    services.recompute_for_investor(inv.pk)
    scored_ids = set(MatchScore.objects.filter(investor=inv).values_list("startup_id", flat=True))
    assert scored_ids == {s_ok.pk}
    assert not scored_ids.intersection({s_draft.pk, s_ready.pk, s_hidden.pk, s_removed.pk})


@pytest.mark.django_db
def test_match_t20_only_active_investors_scored(startup):
    inv_active = make_investor({})
    inv_pending = make_investor({}, status=UserStatus.PENDING_VERIFICATION)
    inv_suspended = make_investor({}, status=UserStatus.SUSPENDED)
    fnd = make_user(Role.FOUNDER)
    s = startup()

    services.recompute_for_startup(s.pk, reason="published")
    inv_ids = set(MatchScore.objects.filter(startup=s).values_list("investor_id", flat=True))
    assert inv_ids == {inv_active.pk}
    assert not inv_ids.intersection({inv_pending.pk, inv_suspended.pk, fnd.pk})


@pytest.mark.django_db(transaction=True)
def test_match_t21_preferences_changed_recomputes_without_notifications(
    investor, startup, drain, eager_celery, notifications_for
):
    inv1 = investor()
    inv2 = investor()
    startups = [startup() for _ in range(5)]
    for s in startups:
        services.recompute_for_startup(s.pk, reason="published")
    old_hashes = set(MatchScore.objects.filter(investor=inv2).values_list("prefs_hash", flat=True))
    count_before = len(notifications_for(inv1))

    profiles.update_profile(inv1, {"risk_appetite": "high"}, actor=inv1)
    drain()

    assert MatchScore.objects.filter(investor=inv1).count() == 5
    assert set(MatchScore.objects.filter(investor=inv1).values_list("score", flat=True)) == {100}
    assert set(MatchScore.objects.filter(investor=inv2).values_list("prefs_hash", flat=True)) == old_hashes
    assert len(notifications_for(inv1)) == count_before


@pytest.mark.django_db
def test_match_t22_recompute_is_idempotent(investor, startup):
    inv = investor()
    s = startup()
    services.recompute_for_investor(inv.pk)
    first = MatchScore.objects.get(investor=inv, startup=s)
    services.recompute_for_investor(inv.pk)
    second = MatchScore.objects.get(investor=inv, startup=s)
    assert MatchScore.objects.filter(investor=inv, startup=s).count() == 1
    assert first.score == second.score
    assert first.prefs_hash == second.prefs_hash


@pytest.mark.django_db
def test_match_t23_batches_of_500(startup):
    for _ in range(1200):
        make_investor({})
    s = startup()
    orig = MatchScore.objects.bulk_create
    batch_sizes: list[int] = []

    def spy_bulk(objs, *args, **kwargs):
        batch_sizes.append(len(objs))
        return orig(objs, *args, **kwargs)

    with patch.object(MatchScore.objects, "bulk_create", side_effect=spy_bulk):
        count = services.recompute_for_startup(s.pk, reason="published")
    assert count == 1200
    assert MatchScore.objects.filter(startup=s).count() == 1200
    assert batch_sizes == [500, 500, 200]


@pytest.mark.django_db(transaction=True)
def test_match_t24_high_match_notification_and_email(
    investor, startup, notifications_for, fake_email, drain, eager_celery
):
    inv = investor({"risk_appetite": "high"})
    s = startup(name="PayGrid", industry="fintech", stage="mvp", funding_ask_minor=10_000_000)
    before_emails = len(fake_email.calls)

    services.recompute_for_startup(s.pk, reason="published")
    drain()

    notifs = notifications_for(inv)
    assert len(notifs) == 1
    n = notifs[0]
    assert n.type == "match.high"
    assert n.body == f"PayGrid fits your stated investment preferences (100% match). {MATCH_DISCLAIMER}"
    assert n.payload["advisory_scope"] == "information_only"
    assert n.payload["disclaimer"] == MATCH_DISCLAIMER
    assert_no_forbidden_wording(n.body)
    assert len(fake_email.calls) == before_emails + 1


@pytest.mark.django_db(transaction=True)
def test_match_t25_t26_t27_notification_rules_and_dedupe(investor, startup, notifications_for, drain, eager_celery):
    inv_ind = investor(
        {
            "industries": ["fintech"],
            "stages": ["growth"],
            "ticket_min_minor": 100,
            "ticket_max_minor": 200,
            "risk_appetite": "low",
        }
    )
    inv_no_ind = investor(
        {
            "industries": ["gaming"],
            "stages": ["growth"],
            "ticket_min_minor": 100,
            "ticket_max_minor": 200,
            "risk_appetite": "low",
        }
    )
    s = startup(name="FinCo", industry="fintech", stage="mvp", funding_ask_minor=10_000_000)

    services.recompute_for_startup(s.pk, reason="published")
    services.recompute_for_startup(s.pk, reason="published")
    drain()

    n_ind = notifications_for(inv_ind)
    assert len(n_ind) == 1
    assert n_ind[0].type == "startup.published"
    assert MATCH_DISCLAIMER in n_ind[0].body
    assert_no_forbidden_wording(n_ind[0].body)
    assert len(notifications_for(inv_no_ind)) == 0


@pytest.mark.django_db(transaction=True)
def test_match_t28_t29_context_versioned_edit_rules(investor, startup, drain, eager_celery, notifications_for):
    inv = investor(
        {
            "industries": ["fintech"],
            "stages": ["mvp"],
            "ticket_min_minor": 5_000_000,
            "ticket_max_minor": 15_000_000,
            "risk_appetite": "high",
        }
    )
    s = startup(industry="fintech", stage="mvp", funding_ask_minor=50_000_000)

    # Initial score: 35 + 20 + 0 + 20 = 75 -> startup.published (not match.high)
    services.recompute_for_startup(s.pk, reason="published")
    assert [n.type for n in notifications_for(inv)] == ["startup.published"]

    # Edit unrelated field -> no recompute enqueued
    s.tagline = "Updated tagline only"
    s.save()
    with patch.object(tasks.recompute_startup, "delay") as spy_delay:
        with transaction.atomic():
            events.emit("context.versioned", {"startup_id": str(s.pk), "version": 2})
        drain()
        spy_delay.assert_not_called()

    # Edit ask into range -> score rises to 100 -> match.high once
    s.funding_ask_minor = 10_000_000
    s.save()
    with transaction.atomic():
        events.emit("context.versioned", {"startup_id": str(s.pk), "version": 3})
    drain()
    assert [n.type for n in notifications_for(inv)] == ["startup.published", "match.high"]

    # Subsequent edit keeping >= 80 sends nothing more
    s.funding_ask_minor = 12_000_000
    s.save()
    with transaction.atomic():
        events.emit("context.versioned", {"startup_id": str(s.pk), "version": 4})
    drain()
    assert len(notifications_for(inv)) == 2


@pytest.mark.django_db
def test_match_t30_ensure_fresh_inline_vs_async(investor, startup, settings):
    inv = investor()
    s1 = startup()
    s2 = startup()

    assert services.ensure_fresh_for_investor(inv) is True
    assert MatchScore.objects.filter(investor=inv, startup__in=[s1, s2]).count() == 2

    # Change prefs hash directly on profile so rows are stale
    inv.investorprofile.risk_appetite = "high"
    inv.investorprofile.save()
    settings.MATCH_INLINE_RECOMPUTE_MAX = 1
    with patch.object(tasks.recompute_investor, "delay") as spy_delay:
        assert services.ensure_fresh_for_investor(inv) is False
        spy_delay.assert_called_once_with(str(inv.pk))


@pytest.mark.django_db
def test_match_t31_rebuild_match_scores_command(investor, startup, notifications_for):
    inv1 = investor()
    inv2 = investor()
    s1 = startup()
    startup()

    out = StringIO()
    call_command("rebuild_match_scores", investor=str(inv1.pk), stdout=out)
    assert "scored=2 investors=1 startups=2" in out.getvalue()
    assert MatchScore.objects.filter(investor=inv1).count() == 2
    assert MatchScore.objects.filter(investor=inv2).count() == 0
    assert notifications_for(inv1) == []

    out2 = StringIO()
    call_command("rebuild_match_scores", startup=str(s1.pk), stdout=out2)
    assert "scored=2 investors=2 startups=1" in out2.getvalue()

    out3 = StringIO()
    call_command("rebuild_match_scores", stdout=out3)
    assert "scored=4 investors=2 startups=2" in out3.getvalue()


@pytest.mark.django_db
def test_match_t32_reconcile_scores_and_beat_schedule(investor, startup):
    inv_active = investor()
    inv_inactive = investor()
    s_ok = startup()
    s_old_hidden = startup(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.HIDDEN)

    services.recompute_for_investor(inv_active.pk)
    services.recompute_for_investor(inv_inactive.pk)

    # Create row with old weights_version
    MatchScore.objects.filter(investor=inv_active, startup=s_ok).update(weights_version="w0")
    # Make s_old_hidden non-scorable for 31 days
    old_dt = timezone.now() - timedelta(days=31)
    MatchScore.objects.create(
        investor=inv_active,
        startup=s_old_hidden,
        score=50,
        breakdown={},
        neutral_factors=[],
        weights_version=MATCH_WEIGHTS_VERSION,
        prefs_hash="a" * 64,
        startup_hash="b" * 64,
        computed_at=old_dt,
    )
    type(s_old_hidden).objects.filter(pk=s_old_hidden.pk).update(updated_at=old_dt)
    # Deactivate inv_inactive
    inv_inactive.status = UserStatus.SUSPENDED
    inv_inactive.save()

    counts = services.reconcile_scores()
    assert counts["deleted_inactive"] >= 1
    assert counts["deleted_non_scorable"] >= 1
    assert MatchScore.objects.get(investor=inv_active, startup=s_ok).weights_version == MATCH_WEIGHTS_VERSION
    assert not MatchScore.objects.filter(investor=inv_inactive).exists()
    assert not MatchScore.objects.filter(startup=s_old_hidden).exists()

    sched = celery_app.conf.beat_schedule["matching-reconcile-scores"]
    assert sched["task"] == "matching.reconcile_scores"
    assert sched["schedule"].hour == {4}
    assert sched["schedule"].minute == {15}


@pytest.mark.django_db
def test_match_t33_celery_task_retry_on_operational_error(investor, startup, eager_celery):
    inv = investor()
    s = startup()

    calls = {"n": 0}
    orig = services.recompute_for_investor

    def flaky(inv_id):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("transient db error")
        return orig(inv_id)

    with patch.object(services, "recompute_for_investor", side_effect=flaky):
        tasks.recompute_investor.delay(str(inv.pk))

    assert calls["n"] == 2
    assert MatchScore.objects.filter(investor=inv, startup=s).count() == 1


@pytest.mark.django_db(transaction=True)
def test_match_t34_privacy_no_preferences_or_pii_in_logs_and_outbox(investor, startup, drain, eager_celery, json_logs):
    investor({"industries": ["cleantech"], "risk_appetite": "low"})
    s = startup(industry="cleantech")
    with transaction.atomic():
        events.emit("startup.published", {"startup_id": str(s.pk)})
    drain()

    for line in json_logs:
        if str(line.get("event", "")).startswith("matching."):
            assert "cleantech" not in str(line)
            assert_no_pii(line)
    for ev in OutboxEvent.objects.filter(type__in=["startup.published", "profile.preferences_changed"]):
        assert_no_pii(ev.payload)
