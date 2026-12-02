"""Shared fixtures: throwaway job kinds, stored notes, on-commit callbacks that really run."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone

from prj_ai_doc_extract.jobs import registry
from prj_ai_doc_extract.jobs.domain import RetryPolicy
from prj_ai_doc_extract.jobs.ports import get_executor
from prj_ai_doc_extract.jobs.registry import ItemHandler, Json, PermanentError, RetryableError
from prj_ai_doc_extract.notes.models import NoteRecord


def old_note(days: int, *, title: str = "note") -> NoteRecord:
    """A stored note last updated ``days`` days ago."""
    when: datetime = timezone.now() - timedelta(days=days)
    return NoteRecord.objects.create(id=uuid4(), title=title, created_at=when, updated_at=when)


class Calls:
    """Thread-safe record of handler calls, by item payload ``n``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counts: Counter[int] = Counter()

    def add(self, n: int) -> int:
        with self._lock:
            self.counts[n] += 1
            return self.counts[n]


def _plan(params: Mapping[str, Any]) -> Sequence[Json]:
    count = params.get("count", 3)
    if not isinstance(count, int) or count < 0:
        raise ValueError("count must be a non-negative integer")
    return [{"n": n} for n in range(count)]


@pytest.fixture
def calls() -> Calls:
    return Calls()


@pytest.fixture
def test_kinds(calls: Calls) -> Iterator[dict[str, str]]:
    """``t.ok`` succeeds; ``t.flaky`` fails its first attempt; ``t.odd_fails`` fails odd ``n`` permanently;
    ``t.always_retry`` always raises RetryableError; ``t.boom`` raises an unexpected error."""

    def ok(payload: Mapping[str, Any]) -> Json:
        calls.add(payload["n"])
        return {"n": payload["n"]}

    def flaky(payload: Mapping[str, Any]) -> Json:
        if calls.add(payload["n"]) == 1:
            raise RetryableError("first attempt fails")
        return {"n": payload["n"]}

    def odd_fails(payload: Mapping[str, Any]) -> Json:
        calls.add(payload["n"])
        if payload["n"] % 2:
            raise PermanentError(f"odd {payload['n']}")
        return {}

    def always_retry(payload: Mapping[str, Any]) -> None:
        calls.add(payload["n"])
        raise RetryableError("try again")

    def boom(payload: Mapping[str, Any]) -> None:
        calls.add(payload["n"])
        raise RuntimeError("unexpected")

    fast = RetryPolicy(max_attempts=3, base_seconds=0.01, cap_seconds=0.02)
    handlers: dict[str, Callable[[Mapping[str, Any]], Json | None]] = {
        "t.ok": ok,
        "t.flaky": flaky,
        "t.odd_fails": odd_fails,
        "t.always_retry": always_retry,
        "t.boom": boom,
    }
    for kind, handle in handlers.items():
        registry.register(ItemHandler(kind, plan=_plan, handle=handle, policy=fast))
    yield {kind: kind for kind in handlers}
    for kind in handlers:
        registry.unregister(kind)


@pytest.fixture
def run_on_commit(
    django_capture_on_commit_callbacks: Any,
) -> Callable[[], AbstractContextManager[Any]]:
    """``with run_on_commit(): ...`` runs the ``transaction.on_commit`` callbacks (the executor's enqueue) of the
    block when it ends, as a real commit would; callbacks added by callbacks (retries) run too."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


@pytest.fixture(autouse=True)
def _fresh_executor() -> Iterator[None]:
    get_executor.cache_clear()
    yield
    get_executor.cache_clear()


OnCommit = Callable[[], AbstractContextManager[Any]]
