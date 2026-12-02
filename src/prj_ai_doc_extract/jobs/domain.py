"""The rules of jobs and their items, free of Django: statuses, transitions, retries, the final status."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PARTIALLY_FAILED = "partially_failed"
    CANCELLED = "cancelled"


class ItemStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


JOB_FINAL = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.PARTIALLY_FAILED, JobStatus.CANCELLED}
)
ITEM_FINAL = frozenset({ItemStatus.SUCCEEDED, ItemStatus.FAILED, ItemStatus.CANCELLED})
RETRYABLE_JOB = frozenset({JobStatus.FAILED, JobStatus.PARTIALLY_FAILED})

JOB_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.PENDING: frozenset({JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.SUCCEEDED}),
    JobStatus.RUNNING: JOB_FINAL,
    JobStatus.FAILED: frozenset({JobStatus.RUNNING}),
    JobStatus.PARTIALLY_FAILED: frozenset({JobStatus.RUNNING}),
    JobStatus.SUCCEEDED: frozenset(),
    JobStatus.CANCELLED: frozenset(),
}
ITEM_TRANSITIONS: dict[ItemStatus, frozenset[ItemStatus]] = {
    ItemStatus.PENDING: frozenset({ItemStatus.RUNNING, ItemStatus.CANCELLED}),
    # back to pending: a retry was scheduled; running -> running: a new worker took over an expired lease
    ItemStatus.RUNNING: frozenset({ItemStatus.RUNNING, ItemStatus.PENDING, *ITEM_FINAL}),
    ItemStatus.FAILED: frozenset({ItemStatus.PENDING}),
    ItemStatus.SUCCEEDED: frozenset(),
    ItemStatus.CANCELLED: frozenset(),
}


class JobError(Exception):
    """A job rule was broken (the API answers 409)."""


class InvalidTransitionError(JobError):
    pass


def check_job_transition(current: JobStatus, new: JobStatus) -> None:
    if new not in JOB_TRANSITIONS[current]:
        raise InvalidTransitionError(f"a {current} job cannot become {new}")


def check_item_transition(current: ItemStatus, new: ItemStatus) -> None:
    if new not in ITEM_TRANSITIONS[current]:
        raise InvalidTransitionError(f"a {current} item cannot become {new}")


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Exponential backoff with full jitter: attempt n waits a random time in [0, min(cap, base * 2**(n-1))]."""

    max_attempts: int = 3
    base_seconds: float = 2.0
    cap_seconds: float = 300.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1 or self.base_seconds <= 0 or self.cap_seconds < self.base_seconds:
            raise ValueError("need max_attempts >= 1 and 0 < base_seconds <= cap_seconds")

    def may_retry(self, attempts: int) -> bool:
        """``attempts`` is how many times the item has run, including the one that just failed."""
        return attempts < self.max_attempts

    def ceiling(self, attempts: int) -> float:
        exponent = min(max(attempts, 1) - 1, 62)
        return min(self.cap_seconds, self.base_seconds * 2.0**exponent)

    def delay(self, attempts: int, rand: Callable[[], float] = random.random) -> float:
        return rand() * self.ceiling(attempts)


@dataclass(frozen=True, slots=True)
class Counts:
    total: int
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0

    @property
    def finished(self) -> int:
        return self.succeeded + self.failed + self.cancelled

    @property
    def is_complete(self) -> bool:
        return self.finished >= self.total

    @property
    def percent(self) -> int:
        return 100 if self.total == 0 else self.finished * 100 // self.total


def final_status(counts: Counts, *, cancel_requested: bool) -> JobStatus | None:
    """The job's status once every item is final, or ``None`` while items are still open."""
    if not counts.is_complete:
        return None
    if cancel_requested and counts.cancelled:
        return JobStatus.CANCELLED
    if counts.failed == 0:
        return (
            JobStatus.SUCCEEDED if counts.succeeded or not counts.cancelled else JobStatus.CANCELLED
        )
    if counts.succeeded == 0:
        return JobStatus.FAILED
    return JobStatus.PARTIALLY_FAILED
