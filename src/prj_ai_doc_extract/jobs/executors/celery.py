"""Celery: one task per item. A retry is a new message with a countdown (the domain's backoff)."""

from __future__ import annotations

from collections.abc import Sequence


class CeleryExecutor:
    def enqueue(self, item_ids: Sequence[int], *, delay_seconds: float = 0.0) -> None:
        from prj_ai_doc_extract.jobs.tasks import process_item  # noqa: PLC0415 - the tasks module needs the Celery app

        for item_id in item_ids:
            process_item.apply_async((item_id,), countdown=max(0.0, delay_seconds))
