"""Job use cases on SQLite with the inline executor (the Postgres-only behaviour is in tests/integration)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone

from prj_ai_doc_extract.jobs import registry, services
from prj_ai_doc_extract.jobs.domain import JobError, RetryPolicy
from prj_ai_doc_extract.jobs.models import Job, JobItem
from prj_ai_doc_extract.jobs.registry import ItemHandler, UnknownKindError
from tests.conftest import Calls, OnCommit

pytestmark = pytest.mark.django_db


def statuses(job: Job) -> list[str]:
    return list(JobItem.objects.filter(job=job).order_by("seq").values_list("status", flat=True))


def test_a_job_runs_every_item_to_succeeded(
    test_kinds: Any, calls: Calls, run_on_commit: OnCommit
) -> None:
    with run_on_commit():
        job, created = services.create_job("t.ok", {"count": 4}, created_by="alice")
    job.refresh_from_db()
    assert created
    assert (job.status, job.total, job.succeeded, job.progress) == ("succeeded", 4, 4, 100)
    assert job.started_at is not None
    assert job.finished_at is not None
    assert calls.counts == {0: 1, 1: 1, 2: 1, 3: 1}
    assert JobItem.objects.filter(job=job, result__n=2).exists()


def test_an_empty_job_is_done_at_once(test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 0})
    assert (job.status, job.total) == ("succeeded", 0)


def test_the_same_idempotency_key_returns_the_first_job(test_kinds: Any) -> None:
    first, created = services.create_job("t.ok", {"count": 1}, idempotency_key="k1")
    again, created_again = services.create_job("t.ok", {"count": 1}, idempotency_key="k1")
    assert created
    assert not created_again
    assert again.pk == first.pk
    assert Job.objects.count() == 1
    with pytest.raises(services.IdempotencyConflictError):
        services.create_job("t.ok", {"count": 2}, idempotency_key="k1")


def test_unknown_kinds_and_bad_params_are_invalid(test_kinds: Any) -> None:
    with pytest.raises(services.InvalidJobError, match="no handler"):
        services.create_job("t.nope")
    with pytest.raises(services.InvalidJobError, match="count"):
        services.create_job("t.ok", {"count": -1})


def test_a_retryable_failure_is_retried(
    test_kinds: Any, calls: Calls, run_on_commit: OnCommit
) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.flaky", {"count": 2})
    job.refresh_from_db()
    assert job.status == "succeeded"
    assert calls.counts == {0: 2, 1: 2}
    assert set(JobItem.objects.filter(job=job).values_list("attempts", flat=True)) == {2}


def test_retries_stop_at_the_kind_limit(
    test_kinds: Any, calls: Calls, run_on_commit: OnCommit
) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.always_retry", {"count": 1})
    job.refresh_from_db()
    item = JobItem.objects.get(job=job)
    assert (job.status, job.failed) == ("failed", 1)
    assert (item.status, item.attempts, calls.counts[0]) == ("failed", 3, 3)
    assert "try again" in item.error


def test_an_unexpected_error_counts_as_retryable(
    test_kinds: Any, calls: Calls, run_on_commit: OnCommit
) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.boom", {"count": 1})
    assert calls.counts[0] == 3
    assert "RuntimeError: unexpected" in JobItem.objects.get(job=job).error


def test_permanent_failures_make_a_partially_failed_job_that_can_be_retried(
    test_kinds: Any, calls: Calls, run_on_commit: OnCommit
) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.odd_fails", {"count": 4})
    job.refresh_from_db()
    assert (job.status, job.succeeded, job.failed) == ("partially_failed", 2, 2)
    assert calls.counts == {0: 1, 1: 1, 2: 1, 3: 1}  # permanent: no retry

    with run_on_commit():
        retried = services.retry_failed(job.pk)
    retried.refresh_from_db()
    assert (retried.status, retried.succeeded, retried.failed) == ("partially_failed", 2, 2)
    assert calls.counts == {0: 1, 1: 2, 2: 1, 3: 2}


def test_only_failed_jobs_can_be_retried(test_kinds: Any, run_on_commit: OnCommit) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.ok", {"count": 1})
    with pytest.raises(JobError, match="only failed"):
        services.retry_failed(job.pk)


def test_retrying_the_failed_items_of_a_failed_job(test_kinds: Any, calls: Calls) -> None:
    registry.register(
        ItemHandler(
            "t.once",
            plan=lambda p: [{"n": 0}],
            handle=lambda p: _fail_first(calls),
            policy=RetryPolicy(1),
        )
    )
    try:
        first_run = services.create_job("t.once")[0]
        services.process(JobItem.objects.get(job=first_run).pk, "w")
        assert services.get_job(first_run.pk).status == "failed"
        job = services.retry_failed(first_run.pk)
        assert (job.status, job.failed, job.finished_at) == ("running", 0, None)
        services.process(JobItem.objects.get(job=job).pk, "w")
        assert services.get_job(job.pk).status == "succeeded"
    finally:
        registry.unregister("t.once")


def _fail_first(calls: Calls) -> dict[str, Any]:
    if calls.add(0) == 1:
        raise registry.PermanentError("first")
    return {}


def test_cancel_cancels_pending_items_and_ends_the_job(test_kinds: Any, calls: Calls) -> None:
    job, _ = services.create_job(
        "t.ok", {"count": 3}
    )  # nothing runs: on_commit callbacks are not executed
    first = JobItem.objects.filter(job=job).order_by("seq").first()
    assert first is not None
    assert services.claim(first.pk, "w1")
    services.run_claimed(first.pk, "w1")

    cancelled = services.cancel_job(job.pk)
    assert (cancelled.status, cancelled.succeeded, cancelled.cancelled) == ("cancelled", 1, 2)
    assert statuses(job) == ["succeeded", "cancelled", "cancelled"]
    assert services.cancel_job(job.pk).status == "cancelled"  # idempotent


def test_a_claimed_item_that_has_not_started_is_cancelled_too(
    test_kinds: Any, calls: Calls
) -> None:
    job, _ = services.create_job("t.ok", {"count": 2})
    first, second = JobItem.objects.filter(job=job).order_by("seq")
    assert services.claim(first.pk, "w1")
    services.cancel_job(job.pk)
    job.refresh_from_db()
    assert (job.status, job.cancelled) == ("running", 1)  # the claimed item is still open
    assert services.run_claimed(first.pk, "w1").status == "cancelled"  # the handler is skipped
    job.refresh_from_db()
    assert (job.status, job.cancelled, calls.counts[0]) == ("cancelled", 2, 0)
    assert statuses(job) == ["cancelled", "cancelled"]
    assert second.pk != first.pk


def test_a_finished_job_cannot_be_cancelled(test_kinds: Any, run_on_commit: OnCommit) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.ok", {"count": 1})
    with pytest.raises(JobError, match="cannot be cancelled"):
        services.cancel_job(job.pk)


def test_a_retry_after_cancel_becomes_cancelled(calls: Calls) -> None:
    def cancel_then_fail(payload: Any) -> None:  # the job is cancelled while the handler runs
        Job.objects.update(cancel_requested=True)
        raise registry.RetryableError("transient")

    registry.register(
        ItemHandler("t.cancel_mid", plan=lambda p: [{"n": 0}], handle=cancel_then_fail)
    )
    try:
        job, _ = services.create_job("t.cancel_mid")
        item = JobItem.objects.get(job=job)
        assert services.process(item.pk, "w1").status == "cancelled"
        job.refresh_from_db()
        assert (job.status, job.cancelled) == ("cancelled", 1)
    finally:
        registry.unregister("t.cancel_mid")


def test_an_expired_lease_is_taken_over_and_the_old_worker_is_ignored(
    test_kinds: Any, calls: Calls
) -> None:
    job, _ = services.create_job("t.ok", {"count": 1})
    item = JobItem.objects.get(job=job)
    now = timezone.now()
    assert services.claim_due("worker-a", now=now) == [item.pk]
    assert services.claim_due("worker-b", now=now) == []  # leased
    later = now + timedelta(seconds=301)
    assert services.claim_due("worker-b", now=later) == [item.pk]
    assert services.run_claimed(item.pk, "worker-b").status == "succeeded"
    assert services.run_claimed(item.pk, "worker-a").status == "lost"
    job.refresh_from_db()
    assert (job.status, job.succeeded) == (
        "succeeded",
        1,
    )  # counted once although the handler ran twice
    assert calls.counts[0] == 2


def test_process_skips_items_that_are_not_due(test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 1})
    item = JobItem.objects.get(job=job)
    JobItem.objects.filter(pk=item.pk).update(next_attempt_at=timezone.now() + timedelta(hours=1))
    assert services.process(item.pk, "w").status == "skipped"


def test_stale_items_are_found(test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 2})
    first, second = JobItem.objects.filter(job=job).order_by("seq")
    now = timezone.now()
    assert services.stale_item_ids(now=now) == []
    assert services.stale_item_ids(now=now + timedelta(minutes=2)) == [first.pk, second.pk]
    services.claim(first.pk, "w")
    assert services.stale_item_ids(now=now + timedelta(minutes=2)) == [second.pk]


def test_reads(test_kinds: Any, run_on_commit: OnCommit) -> None:
    with run_on_commit():
        job, _ = services.create_job("t.odd_fails", {"count": 3})
    assert services.get_job(job.pk).pk == job.pk
    assert [j.pk for j in services.list_jobs()] == [job.pk]
    assert [i.seq for i in services.list_items(job.pk, status="failed")] == [1]
    assert len(services.list_items(job.pk, limit=2)) == 2
    with pytest.raises(services.JobNotFoundError):
        services.get_job(uuid4())
    with pytest.raises(services.JobNotFoundError):
        services.cancel_job(uuid4())


def test_registry_refuses_a_second_handler_for_a_kind(test_kinds: Any) -> None:
    with pytest.raises(ValueError, match="already registered"):
        registry.register(ItemHandler("t.ok", plan=lambda p: [], handle=lambda p: None))
    assert "t.ok" in registry.kinds()
    with pytest.raises(UnknownKindError):
        registry.get("t.missing")
