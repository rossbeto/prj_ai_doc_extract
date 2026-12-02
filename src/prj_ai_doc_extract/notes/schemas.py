"""Request and response bodies of the notes API."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from ninja import Schema
from pydantic import Field

from .domain import BODY_MAX, TITLE_MAX


class NoteIn(Schema):
    title: str = Field(min_length=1, max_length=TITLE_MAX)
    body: str = Field(default="", max_length=BODY_MAX)


class NoteOut(Schema):
    id: UUID
    title: str
    body: str
    archived: bool
    created_at: datetime
    updated_at: datetime
