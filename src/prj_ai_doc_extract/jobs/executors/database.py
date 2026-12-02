"""The database queue: no broker; ``manage.py run_job_worker`` polls for due items (SKIP LOCKED + a lease)."""

from __future__ import annotations

import socket
import threading
import uuid
from collections.abc import Callable, Sequence

import structlog

from prj_ai_doc_extract.jobs import services

log = structlog.get_logger()


class DatabaseExecutor:
    def enqueue(self, item_ids: Sequence[int], *, delay_seconds: float = 0.0) -> None:
        """Nothing to send: the rows are the queue (``next_attempt_at`` already holds the backoff)."""


def worker_name() -> str:
    return f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"


def run_once(worker: str, *, batch: int = 10) -> int:
    """Claim a batch and run it; returns how many items were claimed."""
    ids = services.claim_due(worker, limit=batch)
    for item_id in ids:
        outcome = services.run_claimed(item_id, worker)
        log.info(
            "job.item",
            item_id=item_id,
            status=outcome.status,
            retry_in=outcome.retry_in,
            worker=worker,
        )
    return len(ids)


def run_forever(
    worker: str,
    *,
    batch: int = 10,
    idle_seconds: float = 1.0,
    stop: threading.Event | None = None,
    on_idle: Callable[[], None] | None = None,
) -> None:
    stop = stop or threading.Event()
    log.info("job.worker.started", worker=worker, batch=batch)
    while not stop.is_set():
        if run_once(worker, batch=batch) == 0:
            if on_idle:
                on_idle()
            stop.wait(idle_seconds)
    log.info("job.worker.stopped", worker=worker)
