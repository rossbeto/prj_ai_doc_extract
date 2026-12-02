"""Celery tasks: run one item; re-send items whose message may be lost (beat, every minute)."""

from __future__ import annotations

from typing import Any

import structlog

from prj_ai_doc_extract.celery import app

from . import services

log = structlog.get_logger()


@app.task(bind=True, name="jobs.process_item", acks_late=True, reject_on_worker_lost=True)
def process_item(self: Any, item_id: int) -> str:
    worker = f"celery:{self.request.hostname}:{self.request.id}"
    outcome = services.process(item_id, worker)
    log.info(
        "job.item", item_id=item_id, status=outcome.status, retry_in=outcome.retry_in, worker=worker
    )
    return outcome.status


@app.task(name="jobs.requeue_stale")
def requeue_stale() -> int:
    ids = services.stale_item_ids()
    for item_id in ids:
        process_item.delay(item_id)
    if ids:
        log.info("job.requeue_stale", count=len(ids))
    return len(ids)
