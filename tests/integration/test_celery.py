"""A real Celery worker (in a thread) on a real Redis runs a job to completion through the Celery executor."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest
from celery.contrib.testing.worker import start_worker

from prj_ai_doc_extract.celery import app
from prj_ai_doc_extract.jobs import services
from prj_ai_doc_extract.jobs.ports import get_executor

pytestmark = [pytest.mark.integration, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def celery_worker(redis_url: str, settings: Any) -> Iterator[None]:
    settings.JOB_EXECUTOR = "celery"
    get_executor.cache_clear()
    app.conf.update(broker_url=redis_url, broker_connection_retry_on_startup=True)
    with start_worker(app, pool="solo", perform_ping_check=False, shutdown_timeout=10):
        yield
    get_executor.cache_clear()


def wait_for(job_id: Any, status: str, timeout: float = 30) -> str:
    deadline = time.monotonic() + timeout
    current = ""
    while time.monotonic() < deadline:
        current = services.get_job(job_id).status
        if current == status:
            break
        time.sleep(0.1)
    return current


def test_a_job_runs_through_celery(celery_worker: None, test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 5})
    assert wait_for(job.pk, "succeeded") == "succeeded"


def test_retries_are_delayed_messages(celery_worker: None, test_kinds: Any) -> None:
    job, _ = services.create_job("t.flaky", {"count": 2})
    assert wait_for(job.pk, "succeeded") == "succeeded"
    assert services.get_job(job.pk).succeeded == 2


def test_requeue_stale_resends_lost_messages(
    celery_worker: None, test_kinds: Any, settings: Any
) -> None:
    settings.JOB_EXECUTOR = "db"  # create the job without sending messages: as if they were lost
    get_executor.cache_clear()
    job, _ = services.create_job("t.ok", {"count": 3})
    from prj_ai_doc_extract.jobs import tasks  # noqa: PLC0415
    from prj_ai_doc_extract.jobs.models import JobItem  # noqa: PLC0415

    JobItem.objects.update(next_attempt_at=job.created_at.replace(year=2000))
    assert tasks.requeue_stale() == 3
    assert wait_for(job.pk, "succeeded") == "succeeded"
