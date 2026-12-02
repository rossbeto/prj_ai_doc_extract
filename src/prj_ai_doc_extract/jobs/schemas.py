"""Request and response bodies of the jobs API."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from ninja import Schema
from pydantic import Field

from .domain import ItemStatus


class JobIn(Schema):
    kind: str = Field(min_length=1, max_length=100)
    params: dict[str, Any] = Field(default_factory=dict)


class JobOut(Schema):
    id: UUID
    kind: str
    status: str
    params: dict[str, Any]
    total: int
    succeeded: int
    failed: int
    cancelled: int
    progress: int
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ItemOut(Schema):
    id: int
    seq: int
    status: str
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str
    attempts: int
    next_attempt_at: datetime
    finished_at: datetime | None


class ItemFilter(Schema):
    status: ItemStatus | None = None
    limit: int = 50
    offset: int = 0
