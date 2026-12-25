"""Celery tasks of the onboarding module (beat entries are in `config/celery.py`)."""

from celery import shared_task

from crowdraise.onboarding import interview


@shared_task(name="onboarding.abandon_stale_interviews")
def abandon_stale_interviews() -> int:
    return interview.abandon_stale()


@shared_task(name="onboarding.run_identity_checks", ignore_result=True)
def run_identity_checks(case_id: str) -> None:
    """Idempotent: does nothing unless the case is still `submitted`. Its AI cost, once a real adapter exists, belongs
    to the `essential` budget class (PLAT-F21)."""
    from crowdraise.onboarding.identity import runner

    runner.run_checks(case_id)


@shared_task(name="onboarding.notify_pending_reviews", ignore_result=True)
def notify_pending_reviews() -> int:
    from crowdraise.onboarding import kyc

    return kyc.notify_pending_reviews()


@shared_task(name="onboarding.purge_kyc_images", ignore_result=True)
def purge_kyc_images() -> dict[str, int]:
    from crowdraise.onboarding import retention

    return retention.purge_kyc_images().__dict__


@shared_task(name="onboarding.accreditation_expiry", ignore_result=True)
def accreditation_expiry() -> dict[str, int]:
    from crowdraise.onboarding.accreditation import service

    return service.run_expiry()
