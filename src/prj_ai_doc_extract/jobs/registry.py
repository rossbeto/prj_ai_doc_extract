"""Item handlers by job kind. A feature registers its kinds at start-up (Django: in ``AppConfig.ready``).

A handler must be idempotent: an item can run more than once (a retry, or a worker that lost its lease).
Raise ``RetryableError`` for a transient failure (retried with the kind's policy) and ``PermanentError`` for one that
will never succeed; any other exception counts as retryable.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .domain import RetryPolicy

Json = dict[str, Any]


class RetryableError(Exception):
    pass


class PermanentError(Exception):
    pass


class UnknownKindError(LookupError):
    def __init__(self, kind: str) -> None:
        super().__init__(f"no handler is registered for job kind {kind!r}")
        self.kind = kind


@dataclass(frozen=True, slots=True)
class ItemHandler:
    kind: str
    plan: Callable[[Mapping[str, Any]], Sequence[Json]]
    """Turns the job's params into one payload per item (called once, when the job is created)."""
    handle: Callable[[Mapping[str, Any]], Json | None]
    """Processes one item's payload; the return value is stored as the item's result."""
    policy: RetryPolicy = field(default_factory=RetryPolicy)


_handlers: dict[str, ItemHandler] = {}


def register(handler: ItemHandler) -> ItemHandler:
    existing = _handlers.get(handler.kind)
    if existing is not None and existing != handler:
        raise ValueError(f"job kind {handler.kind!r} is already registered")
    _handlers[handler.kind] = handler
    return handler


def get(kind: str) -> ItemHandler:
    try:
        return _handlers[kind]
    except KeyError:
        raise UnknownKindError(kind) from None


def kinds() -> list[str]:
    return sorted(_handlers)


def unregister(kind: str) -> None:
    """For tests that register a throwaway kind."""
    _handlers.pop(kind, None)
