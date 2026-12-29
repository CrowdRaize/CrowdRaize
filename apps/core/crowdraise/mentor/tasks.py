from typing import Any

from botocore.exceptions import BotoCoreError, ClientError
from celery import shared_task

from crowdraise.mentor import kb, memory
from crowdraise.mentor.models import KnowledgeDoc
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

PROVIDER_DELAYS_S = (60, 300)
POLL_SECONDS = 5
MAX_POLLS = 36


@shared_task(name="mentor.index_kb_document", ignore_result=True, acks_late=True, bind=True, max_retries=None)
def index_kb_document(self: Any, kb_doc_id: str, failures: int = 0, polls: int = 0) -> None:
    """Hand the document to ADVS, then look every few seconds until ADVS has indexed it. The two kinds of retry are
    counted separately (`failures`, `polls`), so waiting never uses up the provider retries."""
    row = KnowledgeDoc.objects.filter(pk=kb_doc_id).select_related("document").first()
    if row is None:
        return
    if row.deleted_at is not None:
        if polls:
            kb.settle(row)  # ADVS may have written the chunks after the document was removed
        return
    if row.status != KnowledgeDoc.Status.PENDING:
        return
    try:
        if polls == 0 and not kb.start_indexing(row):
            return
        if kb.settle(row, give_up=polls >= MAX_POLLS):
            return
    except (ProviderError, ProviderUnavailable, BotoCoreError, ClientError) as exc:
        if failures >= len(PROVIDER_DELAYS_S):
            kb.mark_index_failed(row)
            return
        raise self.retry(
            args=(kb_doc_id,),
            kwargs={"failures": failures + 1, "polls": polls},
            countdown=PROVIDER_DELAYS_S[failures],
            exc=exc,
        ) from exc
    raise self.retry(args=(kb_doc_id,), kwargs={"failures": failures, "polls": polls + 1}, countdown=POLL_SECONDS)


@shared_task(name="mentor.update_memory", ignore_result=True, acks_late=True)
def update_memory(thread_id: str) -> None:
    if memory.update_summary(thread_id):
        update_memory.delay(thread_id)
