"""The example feature's domain: notes that can be edited until they are archived.

Delete this module (and the models, services, API, views and tests that use it) when you start your own
project.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

TITLE_MAX = 200
BODY_MAX = 10_000


class NoteError(Exception):
    """A business rule was broken."""


class InvalidNoteError(NoteError):
    """The title or body is not acceptable."""


class NoteArchivedError(NoteError):
    """Archived notes are read-only."""


@dataclass(frozen=True, slots=True)
class Note:
    id: UUID
    title: str
    body: str
    archived: bool
    created_at: datetime
    updated_at: datetime


def _validate(title: str, body: str) -> tuple[str, str]:
    title = title.strip()
    if not 1 <= len(title) <= TITLE_MAX:
        raise InvalidNoteError(f"title must be 1 to {TITLE_MAX} characters")
    if len(body) > BODY_MAX:
        raise InvalidNoteError(f"body must be at most {BODY_MAX} characters")
    return title, body


def new_note(note_id: UUID, title: str, body: str, *, now: datetime) -> Note:
    title, body = _validate(title, body)
    return Note(note_id, title, body, archived=False, created_at=now, updated_at=now)


def edit(note: Note, title: str, body: str, *, now: datetime) -> Note:
    if note.archived:
        raise NoteArchivedError("archived notes cannot be edited")
    title, body = _validate(title, body)
    return replace(note, title=title, body=body, updated_at=now)


def archive(note: Note, *, now: datetime) -> Note:
    """Archiving is idempotent: archiving an archived note changes nothing."""
    return note if note.archived else replace(note, archived=True, updated_at=now)
