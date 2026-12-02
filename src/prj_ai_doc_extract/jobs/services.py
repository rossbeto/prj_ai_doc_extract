"""Use cases of jobs: create, claim, run, finish, cancel, retry. The only code that writes Job/JobItem rows.

Concurrency (D-23): an item is claimed under ``SELECT … FOR UPDATE SKIP LOCKED`` and leased to one worker until
``locked_until``. The handler runs outside any transaction. Its outcome is written in one transaction that locks the
job row first, so the job counters (``F()`` updates) and the job's final status change exactly once, without chords.
A worker that outlived its lease finds the item taken over and its outcome is dropped (handlers are idempotent).
"""

from __future__ import annotations

import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from . import registry
from .domain import (
    ITEM_FINAL,
    JOB_FINAL,
    RETRYABLE_JOB,
    ItemStatus,
    JobError,
    JobStatus,
    check_item_transition,
    check_job_transition,
    final_status,
)
from .models import Job, JobItem
from .ports import get_executor
from .registry import PermanentError

ERROR_MAX = 4000


class JobNotFoundError(Exception):
    def __init__(self, job_id: UUID) -> None:
        super().__init__(f"job {job_id} does not exist")
        self.job_id = job_id


class IdempotencyConflictError(JobError):
    pass


class InvalidJobError(Exception):
    """The kind is unknown or its params are not acceptable (the API answers 422)."""


@dataclass(frozen=True, slots=True)
class Outcome:
    """What happened to one item run."""

    item_id: int
    status: str  # an ItemStatus, or "skipped" (not claimable) / "lost" (the lease was taken over)
    retry_in: float | None = None


def _now() -> datetime:
    return timezone.now()


def _lease(now: datetime) -> datetime:
    return now + timedelta(seconds=settings.JOB_LEASE_SECONDS)


def _enqueue_on_commit(item_ids: Sequence[int], delay_seconds: float = 0.0) -> None:
    if item_ids:
        ids = list(item_ids)
        transaction.on_commit(lambda: get_executor().enqueue(ids, delay_seconds=delay_seconds))


# --- create / read ---------------------------------------------------------------------------------------------


def create_job(
    kind: str,
    params: Mapping[str, Any] | None = None,
    *,
    idempotency_key: str | None = None,
    created_by: str = "",
    now: datetime | None = None,
) -> tuple[Job, bool]:
    """Create a job and its items; returns ``(job, created)``. The same key and params return the first job."""
    try:
        handler = registry.get(kind)
    except registry.UnknownKindError as exc:
        raise InvalidJobError(str(exc)) from exc
    params = dict(params or {})
    if idempotency_key:
        existing = Job.objects.filter(kind=kind, idempotency_key=idempotency_key).first()
        if existing is not None:
            return _same_request(existing, params), False
    now = now or _now()
    try:
        payloads = list(handler.plan(params))
    except (PermanentError, ValueError, TypeError) as exc:
        raise InvalidJobError(f"{kind}: {exc}") from exc
    try:
        with transaction.atomic():
            status = JobStatus.PENDING if payloads else JobStatus.SUCCEEDED
            job = Job.objects.create(
                kind=kind,
                params=params,
                idempotency_key=idempotency_key or None,
                created_by=created_by,
                total=len(payloads),
                status=status,
                finished_at=None if payloads else now,
            )
            items = JobItem.objects.bulk_create(
                JobItem(job=job, seq=seq, payload=payload, next_attempt_at=now)
                for seq, payload in enumerate(payloads)
            )
            _enqueue_on_commit([i.pk for i in items])
    except IntegrityError:  # a concurrent request with the same key won the race
        if not idempotency_key:
            raise
        return _same_request(
            Job.objects.get(kind=kind, idempotency_key=idempotency_key), params
        ), False
    return job, True


def _same_request(job: Job, params: Mapping[str, Any]) -> Job:
    if job.params != params:
        raise IdempotencyConflictError("this Idempotency-Key was used for a job with other params")
    return job


def get_job(job_id: UUID) -> Job:
    try:
        return Job.objects.get(pk=job_id)
    except Job.DoesNotExist:
        raise JobNotFoundError(job_id) from None


def list_jobs(*, limit: int = 20, offset: int = 0) -> list[Job]:
    return list(Job.objects.all()[max(0, offset) : max(0, offset) + max(1, min(limit, 100))])


def list_items(
    job_id: UUID, *, status: str | None = None, limit: int = 50, offset: int = 0
) -> list[JobItem]:
    query = JobItem.objects.filter(job=get_job(job_id))
    if status:
        query = query.filter(status=status)
    return list(query[max(0, offset) : max(0, offset) + max(1, min(limit, 500))])


# --- claim -----------------------------------------------------------------------------------------------------


def _claimable(now: datetime) -> Q:
    due = Q(status=ItemStatus.PENDING, next_attempt_at__lte=now)
    expired = Q(status=ItemStatus.RUNNING, locked_until__lt=now)
    return due | expired


def _take(query: QuerySet[JobItem], worker: str, now: datetime) -> list[int]:
    """Lease the selected (locked) items to ``worker``; marks their jobs running."""
    ids = list(query.values_list("pk", flat=True))
    if ids:
        JobItem.objects.filter(pk__in=ids).update(
            status=ItemStatus.RUNNING,
            locked_by=worker,
            locked_until=_lease(now),
            attempts=F("attempts") + 1,
            started_at=now,
        )
        job_ids = JobItem.objects.filter(pk__in=ids).values("job_id")
        Job.objects.filter(pk__in=job_ids, status=JobStatus.PENDING).update(
            status=JobStatus.RUNNING, started_at=now
        )
    return ids


def claim_due(worker: str, *, limit: int = 10, now: datetime | None = None) -> list[int]:
    """The database executor's poll: lease up to ``limit`` due (or abandoned) items to ``worker``."""
    now = now or _now()
    with transaction.atomic():
        query = (
            JobItem.objects.select_for_update(skip_locked=True)
            .filter(_claimable(now))
            .order_by("next_attempt_at", "pk")[:limit]
        )
        return _take(query, worker, now)


def claim(item_id: int, worker: str, *, now: datetime | None = None) -> bool:
    """Lease one item (the Celery task's first step). False when it is not due, finished, or leased elsewhere."""
    now = now or _now()
    with transaction.atomic():
        query = JobItem.objects.select_for_update(skip_locked=True).filter(
            _claimable(now), pk=item_id
        )
        return bool(_take(query, worker, now))


# --- run / finish ----------------------------------------------------------------------------------------------


def process(item_id: int, worker: str, *, now: datetime | None = None) -> Outcome:
    """Claim and run one item: what the Celery task and the inline executor do."""
    if not claim(item_id, worker, now=now):
        return Outcome(item_id, "skipped")
    return run_claimed(item_id, worker)


def run_claimed(item_id: int, worker: str) -> Outcome:
    """Run the handler of an item leased to ``worker`` (outside any transaction), then record the outcome."""
    item = JobItem.objects.select_related("job").get(pk=item_id)
    if item.job.cancel_requested:
        return _finish(item_id, worker, ItemStatus.CANCELLED)
    handler = registry.get(item.job.kind)
    try:
        result = handler.handle(item.payload)
    except PermanentError as exc:
        return _finish(item_id, worker, ItemStatus.FAILED, error=_describe(exc))
    except Exception as exc:  # every other failure is retryable by contract
        if handler.policy.may_retry(item.attempts):
            delay = handler.policy.delay(item.attempts)
            return _finish(
                item_id, worker, ItemStatus.PENDING, error=_describe(exc), retry_in=delay
            )
        return _finish(item_id, worker, ItemStatus.FAILED, error=_describe(exc))
    return _finish(item_id, worker, ItemStatus.SUCCEEDED, result=result)


def _describe(exc: BaseException) -> str:
    return "".join(traceback.format_exception_only(exc)).strip()[:ERROR_MAX]


def _finish(
    item_id: int,
    worker: str,
    status: ItemStatus,
    *,
    result: dict[str, Any] | None = None,
    error: str = "",
    retry_in: float | None = None,
) -> Outcome:
    now = _now()
    with transaction.atomic():
        job_id = JobItem.objects.values_list("job_id", flat=True).get(pk=item_id)
        job = Job.objects.select_for_update().get(
            pk=job_id
        )  # the job row first: one finisher at a time
        item = JobItem.objects.select_for_update().get(pk=item_id)
        if item.status != ItemStatus.RUNNING or item.locked_by != worker:
            return Outcome(item_id, "lost")
        if status == ItemStatus.PENDING and job.cancel_requested:
            status, retry_in = ItemStatus.CANCELLED, None
        check_item_transition(ItemStatus(item.status), status)
        item.status, item.error, item.locked_by, item.locked_until = status, error, "", None
        if status == ItemStatus.PENDING:
            item.next_attempt_at = now + timedelta(seconds=retry_in or 0)
        else:
            item.result, item.finished_at = result, now
        item.save(
            update_fields=[
                "status",
                "error",
                "locked_by",
                "locked_until",
                "next_attempt_at",
                "result",
                "finished_at",
            ]
        )
        if status in ITEM_FINAL:
            Job.objects.filter(pk=job.pk).update(**{status.value: F(status.value) + 1})
            _finalize(job.pk, now)
        else:
            _enqueue_on_commit([item_id], delay_seconds=retry_in or 0.0)
    return Outcome(item_id, status.value, retry_in)


def _finalize(job_id: UUID, now: datetime) -> None:
    """Inside the transaction holding the job row lock: set the final status once every item is final."""
    job = Job.objects.get(pk=job_id)
    if job.status in JOB_FINAL:
        return
    final = final_status(job.counts, cancel_requested=job.cancel_requested)
    if final is not None:
        check_job_transition(JobStatus(job.status), final)
        Job.objects.filter(pk=job_id).update(status=final, finished_at=now)


# --- cancel / retry --------------------------------------------------------------------------------------------


def cancel_job(job_id: UUID, *, now: datetime | None = None) -> Job:
    """Pending items are cancelled now; running items finish (their outcome still counts)."""
    now = now or _now()
    with transaction.atomic():
        job = _locked(job_id)
        if job.status in JOB_FINAL:
            if job.status == JobStatus.CANCELLED:
                return job
            raise JobError(f"a {job.status} job cannot be cancelled")
        cancelled = JobItem.objects.filter(job=job, status=ItemStatus.PENDING).update(
            status=ItemStatus.CANCELLED, finished_at=now
        )
        Job.objects.filter(pk=job.pk).update(
            cancel_requested=True, cancelled=F("cancelled") + cancelled
        )
        _finalize(job.pk, now)
    return get_job(job_id)


def retry_failed(job_id: UUID, *, now: datetime | None = None) -> Job:
    """Run a failed or partially failed job's failed items again, from attempt 1."""
    now = now or _now()
    with transaction.atomic():
        job = _locked(job_id)
        if job.status not in RETRYABLE_JOB:
            raise JobError(
                f"only failed or partially failed jobs can be retried, this one is {job.status}"
            )
        check_job_transition(JobStatus(job.status), JobStatus.RUNNING)
        failed = JobItem.objects.filter(job=job, status=ItemStatus.FAILED)
        ids = list(failed.values_list("pk", flat=True))
        failed.update(
            status=ItemStatus.PENDING, attempts=0, error="", next_attempt_at=now, finished_at=None
        )
        Job.objects.filter(pk=job.pk).update(
            status=JobStatus.RUNNING, failed=F("failed") - len(ids), finished_at=None
        )
        _enqueue_on_commit(ids)
    return get_job(job_id)


def _locked(job_id: UUID) -> Job:
    try:
        return Job.objects.select_for_update().get(pk=job_id)
    except Job.DoesNotExist:
        raise JobNotFoundError(job_id) from None


# --- housekeeping ----------------------------------------------------------------------------------------------


def stale_item_ids(
    *, grace_seconds: int = 60, limit: int = 500, now: datetime | None = None
) -> list[int]:
    """Items whose message may be lost: due for a while but not running, or leased past their lease.

    The Celery beat schedule re-enqueues them (``claim`` keeps a duplicate message harmless).
    """
    now = now or _now()
    late = now - timedelta(seconds=grace_seconds)
    query = JobItem.objects.filter(
        Q(status=ItemStatus.PENDING, next_attempt_at__lt=late)
        | Q(status=ItemStatus.RUNNING, locked_until__lt=now)
    )
    return list(query.order_by("next_attempt_at").values_list("pk", flat=True)[:limit])
