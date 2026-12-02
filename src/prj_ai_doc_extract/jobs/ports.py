"""The executor port: how items get run. ``services`` only sees this protocol; ``JOB_EXECUTOR`` picks the adapter."""

from __future__ import annotations

from collections.abc import Sequence
from functools import cache
from typing import Protocol, cast

from django.conf import settings
from django.utils.module_loading import import_string

ADAPTERS = {
    "celery": "{pkg}.jobs.executors.celery.CeleryExecutor",
    "db": "{pkg}.jobs.executors.database.DatabaseExecutor",
    "inline": "{pkg}.jobs.executors.inline.InlineExecutor",
}


class Executor(Protocol):
    def enqueue(self, item_ids: Sequence[int], *, delay_seconds: float = 0.0) -> None:
        """Arrange for these items to be processed (called after the transaction that made them due commits)."""
        ...


@cache
def get_executor() -> Executor:
    package = __name__.rsplit(".", 2)[0]
    return cast("Executor", import_string(ADAPTERS[settings.JOB_EXECUTOR].format(pkg=package))())
