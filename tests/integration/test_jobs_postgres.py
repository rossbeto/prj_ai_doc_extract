"""What only a real Postgres can prove: SKIP LOCKED claims, leases, and the exactly-once finish under concurrency."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.core.management import call_command
from django.db import connection, connections
from django.utils import timezone

from prj_ai_doc_extract.jobs import registry, services
from prj_ai_doc_extract.jobs.executors import database
from prj_ai_doc_extract.jobs.models import Job, JobItem
from prj_ai_doc_extract.jobs.ports import get_executor
from prj_ai_doc_extract.jobs.registry import ItemHandler
from tests.conftest import Calls

pytestmark = [pytest.mark.integration, pytest.mark.django_db(transaction=True)]


@pytest.fixture(autouse=True)
def _db_executor(settings: Any) -> None:
    settings.JOB_EXECUTOR = "db"  # enqueue is a no-op: the tests drive the workers
    get_executor.cache_clear()


def in_threads(count: int, target: Callable[[int], None]) -> None:
    errors: list[BaseException] = []

    def run(n: int) -> None:
        try:
            target(n)
        except BaseException as exc:  # reported below, in the test's thread
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(n,)) for n in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors, errors


def test_it_runs_on_postgres() -> None:
    assert connection.vendor == "postgresql"


def test_four_workers_never_process_one_item_twice(calls: Calls) -> None:
    def slow(payload: Any) -> dict[str, Any]:
        calls.add(payload["n"])
        time.sleep(0.005)
        return {}

    registry.register(
        ItemHandler("t.slow", plan=lambda p: [{"n": n} for n in range(60)], handle=slow)
    )
    try:
        job, _ = services.create_job("t.slow")

        processed = [0] * 4

        def worker(n: int) -> None:
            while claimed := database.run_once(f"worker-{n}", batch=3):
                processed[n] += claimed

        in_threads(4, worker)
    finally:
        registry.unregister("t.slow")
    job.refresh_from_db()
    assert (job.status, job.total, job.succeeded, job.failed) == ("succeeded", 60, 60, 0)
    assert sorted(calls.counts) == list(range(60))
    assert set(calls.counts.values()) == {1}, "an item ran twice"
    assert sum(processed) == 60
    assert sum(1 for count in processed if count) > 1, "the work was shared"


def test_concurrent_claims_never_overlap(test_kinds: Any) -> None:
    services.create_job("t.ok", {"count": 40})
    claimed: dict[int, list[int]] = {}
    lock = threading.Lock()

    def claim(n: int) -> None:
        ids = services.claim_due(f"w{n}", limit=10)
        with lock:
            claimed[n] = ids

    in_threads(8, claim)
    every = [i for ids in claimed.values() for i in ids]
    assert len(every) == len(set(every)) == 40


def test_concurrent_finishes_set_the_final_status_once(test_kinds: Any) -> None:
    job, _ = services.create_job("t.odd_fails", {"count": 20})
    ids = services.claim_due("w", limit=20)

    def finish(n: int) -> None:
        for item_id in ids[n::5]:
            services.run_claimed(item_id, "w")

    in_threads(5, finish)
    job.refresh_from_db()
    assert (job.status, job.succeeded, job.failed) == ("partially_failed", 10, 10)
    assert job.finished_at is not None


def test_an_expired_lease_is_taken_over_by_another_worker(
    test_kinds: Any, calls: Calls, settings: Any
) -> None:
    """A worker that dies mid-item: its lease runs out, another worker takes the item, the job still finishes."""
    settings.JOB_LEASE_SECONDS = 1
    job, _ = services.create_job("t.ok", {"count": 2})
    stuck = services.claim_due("dead-worker", limit=1)
    assert len(stuck) == 1
    assert database.run_once("live-worker") == 1  # the other item
    assert services.claim_due("live-worker") == []  # the dead worker's item is still leased
    time.sleep(1.2)
    assert database.run_once("live-worker") == 1
    assert services.run_claimed(stuck[0], "dead-worker").status == "lost"  # it came back: ignored
    job.refresh_from_db()
    assert (job.status, job.succeeded) == ("succeeded", 2)
    assert JobItem.objects.get(pk=stuck[0]).attempts == 2


def test_a_job_cancelled_half_way(test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 10})
    assert database.run_once("w", batch=4) == 4
    running = services.claim_due("w", limit=1)
    services.cancel_job(job.pk)
    services.run_claimed(running[0], "w")
    assert database.run_once("w") == 0
    job.refresh_from_db()
    assert (job.status, job.succeeded, job.cancelled, job.counts.finished) == (
        "cancelled",
        4,
        6,
        10,
    )


def test_retries_wait_for_their_backoff(test_kinds: Any, calls: Calls) -> None:
    job, _ = services.create_job("t.flaky", {"count": 1})
    assert database.run_once("w") == 1
    item = JobItem.objects.get(job=job)
    assert (item.status, item.attempts) == ("pending", 1)
    assert item.next_attempt_at > timezone.now() - timedelta(seconds=1)
    time.sleep(0.05)
    assert database.run_once("w") == 1
    job.refresh_from_db()
    assert job.status == "succeeded"


def test_the_worker_loop_in_a_thread(test_kinds: Any) -> None:
    stop = threading.Event()

    def loop() -> None:
        try:
            database.run_forever("loop", idle_seconds=0.05, stop=stop)
        finally:
            connections.close_all()

    thread = threading.Thread(target=loop)
    thread.start()
    try:
        job, _ = services.create_job("t.ok", {"count": 5})
        deadline = time.monotonic() + 20
        while services.get_job(job.pk).status != "succeeded" and time.monotonic() < deadline:
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert services.get_job(job.pk).status == "succeeded"


def test_migrations_go_down_and_up() -> None:
    call_command("migrate", "jobs", "zero", verbosity=0)
    call_command("migrate", "notes", "zero", verbosity=0)
    call_command("migrate", verbosity=0)
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)
    assert Job.objects.count() == 0
