"""Scheduled audit work. PLAT-F07 wraps `verify_chain_daily` as a Celery beat task at 03:00 UTC."""

import structlog
from celery import shared_task

from crowdraise.audit.services import VerifyResult, verify

logger = structlog.get_logger(__name__)


def on_chain_invalid(result: VerifyResult) -> None:
    """Call site for the admin notification PLAT-F16 adds. A no-op until then."""


def verify_chain_daily() -> VerifyResult:
    result = verify()
    if result.valid:
        logger.info("audit.chain_verified", checked=result.checked)
    else:
        logger.error("audit.chain_invalid", first_invalid_seq=result.first_invalid_seq, checked=result.checked)
        on_chain_invalid(result)
    return result


@shared_task(name="audit.verify_chain_daily", ignore_result=True)
def verify_chain_daily_task() -> bool:
    """Daily 03:00 UTC (beat): wraps `verify_chain_daily`."""
    return verify_chain_daily().valid
