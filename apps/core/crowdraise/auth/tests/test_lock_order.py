"""A user-row lock held while waiting for the audit lock must not block foreign-key checks on that user.

Django checks foreign keys at commit, while the transaction still holds the audit advisory lock, with
`SELECT 1 FROM accounts_user ... FOR KEY SHARE`. `FOR UPDATE` on the user row blocks that check, which made the two
transactions wait for each other; `FOR NO KEY UPDATE` does not.
"""

import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

import pytest
from django.db import connection, connections, transaction

from crowdraise.accounts.models import User, UserStatus
from crowdraise.accounts.status import set_status
from crowdraise.audit import services as audit
from crowdraise.audit.models import AuditLog
from crowdraise.auth import sessions
from crowdraise.auth.tests.conftest import login, make_api
from crowdraise.auth.tests.factories import PASSWORD, UserFactory, mfa_family

pytestmark = pytest.mark.django_db(transaction=True)


def sign_in(user: User) -> None:
    response = login(make_api("web"), user.email, PASSWORD)
    assert response.status_code == 200, response.content


def sign_out_everywhere(user: User) -> None:
    sessions.revoke_all(user, "logout_all")


def suspend(user: User) -> None:
    set_status(user, UserStatus.SUSPENDED, actor=None)


def wait_until_blocked_on_audit_lock(future: Future[None]) -> None:
    """Return once another connection is queued for the audit lock, so the interleaving never depends on timing."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if future.done():
            future.result()
            pytest.fail("the other transaction finished without waiting for the audit lock")
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted AND objid = %s"
                " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
                [audit.AUDIT_LOCK_ID],
            )
            if cursor.fetchone()[0]:
                return
        time.sleep(0.02)
    pytest.fail("the other transaction never reached the audit lock")


@pytest.mark.parametrize("change_user", [sign_in, sign_out_everywhere, suspend])
def test_user_row_lock_does_not_deadlock_with_a_commit_holding_the_audit_lock(
    change_user: Callable[[User], None],
) -> None:
    user = UserFactory()

    def run() -> None:
        try:
            change_user(user)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            mfa_family(user)  # any row that references the user: its foreign key is checked at commit
            audit.record(actor=user, action="lock.test", target_type="user", target_id=user.pk)
            future: Future[Any] = pool.submit(run)
            wait_until_blocked_on_audit_lock(future)
        future.result(timeout=30)

    result = audit.verify()
    assert result.valid and result.checked == AuditLog.objects.count() >= 2
