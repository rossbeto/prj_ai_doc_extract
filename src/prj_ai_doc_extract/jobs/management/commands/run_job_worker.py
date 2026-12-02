"""``manage.py run_job_worker``: the database executor's worker (stops cleanly on SIGTERM/SIGINT)."""

from __future__ import annotations

import signal
import threading
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand

from prj_ai_doc_extract.jobs.executors import database


class Command(BaseCommand):
    help = "Process due job items from the database queue."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--batch", type=int, default=10)
        parser.add_argument("--idle-seconds", type=float, default=1.0)
        parser.add_argument("--once", action="store_true", help="Process one batch and exit.")

    def handle(self, *args: Any, **options: Any) -> None:  # noqa: ARG002
        worker = database.worker_name()
        if options["once"]:
            count = database.run_once(worker, batch=options["batch"])
            self.stdout.write(f"processed {count} item(s)")
            return
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        database.run_forever(
            worker, batch=options["batch"], idle_seconds=options["idle_seconds"], stop=stop
        )
