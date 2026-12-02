from __future__ import annotations

import threading
from typing import Any

import pytest
from django.core.management import call_command

from prj_ai_doc_extract.jobs import services
from prj_ai_doc_extract.jobs.executors import database
from prj_ai_doc_extract.jobs.executors.inline import InlineExecutor
from prj_ai_doc_extract.jobs.models import Job, JobItem
from prj_ai_doc_extract.jobs.ports import get_executor

pytestmark = pytest.mark.django_db


def test_the_setting_picks_the_executor(settings: Any) -> None:
    assert isinstance(get_executor(), InlineExecutor)
    get_executor.cache_clear()
    settings.JOB_EXECUTOR = "db"
    assert isinstance(get_executor(), database.DatabaseExecutor)


def test_the_database_worker_processes_due_items(test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 3})
    ids = list(JobItem.objects.values_list("pk", flat=True))
    database.DatabaseExecutor().enqueue(ids)  # a no-op: the rows are the queue
    assert database.run_once("w", batch=2) == 2
    assert database.run_once("w", batch=2) == 1
    assert database.run_once("w") == 0
    job.refresh_from_db()
    assert job.status == "succeeded"


def test_the_worker_loop_stops_when_asked(test_kinds: Any) -> None:
    services.create_job("t.ok", {"count": 2})
    stop = threading.Event()
    database.run_forever(database.worker_name(), idle_seconds=0, stop=stop, on_idle=stop.set)
    assert Job.objects.get().status == "succeeded"


def test_the_worker_command_once(test_kinds: Any, capsys: Any) -> None:
    services.create_job("t.ok", {"count": 1})
    call_command("run_job_worker", "--once")
    assert "processed 1 item(s)" in capsys.readouterr().out


def test_the_celery_executor_sends_one_message_per_item(monkeypatch: pytest.MonkeyPatch) -> None:
    from prj_ai_doc_extract.jobs import tasks  # noqa: PLC0415
    from prj_ai_doc_extract.jobs.executors.celery import CeleryExecutor  # noqa: PLC0415

    sent: list[tuple[Any, float]] = []
    monkeypatch.setattr(
        tasks.process_item, "apply_async", lambda args, countdown: sent.append((args, countdown))
    )
    CeleryExecutor().enqueue([7, 8], delay_seconds=1.5)
    assert sent == [((7,), 1.5), ((8,), 1.5)]


def test_the_celery_tasks(test_kinds: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from prj_ai_doc_extract.jobs import tasks  # noqa: PLC0415

    job, _ = services.create_job("t.ok", {"count": 1})
    item_id = JobItem.objects.get(job=job).pk
    assert tasks.process_item.apply(args=(item_id,)).get() == "succeeded"

    services.create_job("t.ok", {"count": 2})
    resent: list[int] = []
    monkeypatch.setattr(tasks.process_item, "delay", resent.append)
    monkeypatch.setattr(services, "stale_item_ids", lambda: [41, 42])
    assert tasks.requeue_stale.apply().get() == 2
    assert resent == [41, 42]
