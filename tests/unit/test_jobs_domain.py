from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from prj_ai_doc_extract.jobs.domain import (
    ITEM_TRANSITIONS,
    JOB_TRANSITIONS,
    Counts,
    InvalidTransitionError,
    ItemStatus,
    JobStatus,
    RetryPolicy,
    check_item_transition,
    check_job_transition,
    final_status,
)


def test_every_status_has_transition_rules() -> None:
    assert set(JOB_TRANSITIONS) == set(JobStatus)
    assert set(ITEM_TRANSITIONS) == set(ItemStatus)


@pytest.mark.parametrize(
    ("current", "new"),
    [
        (JobStatus.PENDING, JobStatus.RUNNING),
        (JobStatus.RUNNING, JobStatus.PARTIALLY_FAILED),
        (JobStatus.FAILED, JobStatus.RUNNING),
        (JobStatus.PENDING, JobStatus.SUCCEEDED),
    ],
)
def test_allowed_job_transitions(current: JobStatus, new: JobStatus) -> None:
    check_job_transition(current, new)


@pytest.mark.parametrize(
    ("current", "new"),
    [
        (JobStatus.SUCCEEDED, JobStatus.RUNNING),
        (JobStatus.CANCELLED, JobStatus.RUNNING),
        (JobStatus.PENDING, JobStatus.FAILED),
    ],
)
def test_forbidden_job_transitions(current: JobStatus, new: JobStatus) -> None:
    with pytest.raises(InvalidTransitionError, match=f"a {current} job cannot become {new}"):
        check_job_transition(current, new)


def test_item_transitions() -> None:
    check_item_transition(ItemStatus.RUNNING, ItemStatus.PENDING)  # a retry
    check_item_transition(ItemStatus.FAILED, ItemStatus.PENDING)  # retry failed items
    with pytest.raises(InvalidTransitionError):
        check_item_transition(ItemStatus.SUCCEEDED, ItemStatus.RUNNING)
    with pytest.raises(InvalidTransitionError):
        check_item_transition(ItemStatus.PENDING, ItemStatus.SUCCEEDED)


@given(attempts=st.integers(min_value=-5, max_value=10_000), r=st.floats(min_value=0, max_value=1))
def test_backoff_stays_within_zero_and_the_cap(attempts: int, r: float) -> None:
    policy = RetryPolicy(max_attempts=5, base_seconds=0.5, cap_seconds=60)
    delay = policy.delay(attempts, rand=lambda: r)
    assert 0 <= delay <= 60
    assert delay <= policy.ceiling(attempts)


def test_backoff_ceiling_doubles_until_the_cap() -> None:
    policy = RetryPolicy(base_seconds=1, cap_seconds=10)
    assert [policy.ceiling(n) for n in range(1, 7)] == [1, 2, 4, 8, 10, 10]
    assert policy.delay(3, rand=lambda: 1.0) == 4


def test_retry_limit() -> None:
    policy = RetryPolicy(max_attempts=3)
    assert policy.may_retry(1)
    assert policy.may_retry(2)
    assert not policy.may_retry(3)


@pytest.mark.parametrize(
    "bad", [{"max_attempts": 0}, {"base_seconds": 0}, {"base_seconds": 5, "cap_seconds": 1}]
)
def test_policy_rejects_nonsense(bad: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="max_attempts"):
        RetryPolicy(**bad)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("counts", "cancel", "expected"),
    [
        (Counts(3, succeeded=2), False, None),
        (Counts(3, succeeded=3), False, JobStatus.SUCCEEDED),
        (Counts(3, failed=3), False, JobStatus.FAILED),
        (Counts(3, succeeded=1, failed=2), False, JobStatus.PARTIALLY_FAILED),
        (Counts(3, succeeded=1, cancelled=2), True, JobStatus.CANCELLED),
        (
            Counts(2, succeeded=2),
            True,
            JobStatus.SUCCEEDED,
        ),  # cancel came after the last item started
        (Counts(0), False, JobStatus.SUCCEEDED),
        (Counts(2, cancelled=2), False, JobStatus.CANCELLED),
    ],
)
def test_final_status_from_counts(counts: Counts, cancel: bool, expected: JobStatus | None) -> None:
    assert final_status(counts, cancel_requested=cancel) == expected


@given(
    total=st.integers(0, 50),
    data=st.data(),
)
def test_progress_is_a_percentage_of_finished_items(total: int, data: st.DataObject) -> None:
    succeeded = data.draw(st.integers(0, total))
    failed = data.draw(st.integers(0, total - succeeded))
    counts = Counts(total, succeeded=succeeded, failed=failed)
    assert 0 <= counts.percent <= 100
    assert (counts.percent == 100) == counts.is_complete
