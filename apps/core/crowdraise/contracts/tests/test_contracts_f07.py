from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone

from crowdraise import contracts
from crowdraise.contracts import services
from crowdraise.contracts.models import Contract, ReleaseAuthorization
from crowdraise.contracts.tests.helpers import agreed_deal
from crowdraise.disputes.services import raise_


@pytest.mark.django_db(transaction=True)
def test_cntr_f07_release_token_is_single_use_and_bound() -> None:
    contract = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    contract.refresh_from_db()
    assert contracts.can_release(contract)
    milestone = uuid4()
    actor = contract.founder
    issued = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor)
    row = ReleaseAuthorization.objects.get(pk=issued.id)
    assert len(issued.token) == 43 and len(row.token_hash) == 64 and issued.token not in repr(issued)
    with pytest.raises(RuntimeError):
        contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)
    for target, amount in [(uuid4(), 120), (milestone, 121)]:
        with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as error:
            contracts.consume_release_authorization(contract.pk, target, amount, issued.token, actor=actor)
        assert error.value.details["reasons"] == ["invalid_or_used_token"]
    other = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=other.pk).update(status="ACTIVE")
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.consume_release_authorization(other.pk, milestone, 120, issued.token, actor=actor)
    assert error.value.details["reasons"] == ["invalid_or_used_token"]
    with transaction.atomic():
        contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized):
        contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)


@pytest.mark.django_db
def test_cntr_f07_rechecks_freeze_and_dispute_cap() -> None:
    contract = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    milestone = uuid4()
    actor = contract.founder
    issued = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor)
    replacement = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor)
    assert ReleaseAuthorization.objects.get(pk=issued.id).revoked_at is not None
    ReleaseAuthorization.objects.filter(pk=replacement.id).update(expires_at=timezone.now())
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.consume_release_authorization(contract.pk, milestone, 120, replacement.token, actor=actor)
    assert error.value.details["reasons"] == ["invalid_or_used_token"]
    issued = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor)
    dispute = raise_(
        subject_type="contract", subject_id=contract.pk, raised_by=actor, reason="Please review the agreed payment."
    )
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)
    assert error.value.details["reasons"] == ["not_active", "dispute_open"]
    assert ReleaseAuthorization.objects.get(pk=issued.id).consumed_at is None
    dispute.frozen_amount_minor = 120
    dispute.save(update_fields=["frozen_amount_minor"])
    with pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor, dispute_id=dispute.pk)
    assert error.value.details["reasons"] == ["dispute_not_applying"]
    dispute.status = "applying"
    dispute.save(update_fields=["status"])
    Contract.objects.filter(pk=contract.pk).update(on_hold=True)
    with pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor, dispute_id=dispute.pk)
    assert error.value.details["reasons"] == ["on_hold"]
    Contract.objects.filter(pk=contract.pk).update(on_hold=False)
    with pytest.raises(contracts.ReleaseNotAuthorized) as error:
        contracts.issue_release_authorization(contract.pk, milestone, 121, actor=actor, dispute_id=dispute.pk)
    assert error.value.details["reasons"] == ["amount_exceeds_frozen"]
    approved = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor, dispute_id=dispute.pk)
    with transaction.atomic():
        contracts.consume_release_authorization(
            contract.pk, milestone, 120, approved.token, actor=actor, dispute_id=dispute.pk
        )


@pytest.mark.django_db(transaction=True)
def test_cntr_f07_concurrent_consumers_and_rollback() -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    contract = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    milestone = uuid4()
    actor = contract.founder
    issued = contracts.issue_release_authorization(contract.pk, milestone, 120, actor=actor)
    with pytest.raises(ValueError, match="rollback"), transaction.atomic():
        contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)
        raise ValueError("rollback")
    assert ReleaseAuthorization.objects.get(pk=issued.id).consumed_at is None
    barrier = Barrier(20)

    def worker() -> bool:
        try:
            barrier.wait(timeout=10)
            with transaction.atomic():
                contracts.consume_release_authorization(contract.pk, milestone, 120, issued.token, actor=actor)
            return True
        except contracts.ReleaseNotAuthorized as error:
            assert error.details["reasons"] == ["invalid_or_used_token"]
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(worker) for _ in range(20)]
        assert sum(future.result(timeout=20) for future in futures) == 1
