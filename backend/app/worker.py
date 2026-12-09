"""Background job queue (Redis + RQ). Workers: `rq worker --url $REDIS_URL documents`."""

import time
from functools import lru_cache

from redis import Redis
from rq import Queue

from app.config import get_settings

QUEUE_NAME = "documents"


@lru_cache
def get_queue() -> Queue:
    return Queue(QUEUE_NAME, connection=Redis.from_url(get_settings().redis_url))


def enqueue_document(document_id: str) -> None:
    if get_settings().inline_jobs:
        from app.services.processing import process_document

        process_document(document_id)
        return
    get_queue().enqueue(
        "app.services.processing.process_document",
        document_id,
        job_id=f"doc-{document_id}-{time.time_ns()}",
        job_timeout=60 * 60,  # 1000-page scans can take a while
        # No RQ-level retry: the pipeline records failures itself (status=failed + error), the LLM
        # client retries transient API errors, and POST /api/jobs/reprocess-failed re-queues the rest.
        result_ttl=24 * 3600,
        failure_ttl=7 * 24 * 3600,
    )
