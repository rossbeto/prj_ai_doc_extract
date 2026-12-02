"""Runs items synchronously in the caller's process (tests and local experiments only)."""

from __future__ import annotations

import os
import time
from collections.abc import Sequence

from prj_ai_doc_extract.jobs import services


class InlineExecutor:
    def enqueue(self, item_ids: Sequence[int], *, delay_seconds: float = 0.0) -> None:
        time.sleep(delay_seconds)  # a retry waits its backoff (tests use policies with tiny delays)
        worker = f"inline:{os.getpid()}"
        for item_id in item_ids:
            services.process(item_id, worker)
