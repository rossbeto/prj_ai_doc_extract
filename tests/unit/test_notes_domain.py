from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from prj_ai_doc_extract.notes.domain import (
    TITLE_MAX,
    InvalidNoteError,
    NoteArchivedError,
    archive,
    edit,
    new_note,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
T1 = T0 + timedelta(minutes=5)


def test_new_note_strips_the_title() -> None:
    note = new_note(uuid4(), "  Groceries ", "milk", now=T0)
    assert (note.title, note.body, note.archived) == ("Groceries", "milk", False)
    assert note.created_at == note.updated_at == T0


@pytest.mark.parametrize("title", ["", "   ", "x" * (TITLE_MAX + 1)])
def test_invalid_titles_are_rejected(title: str) -> None:
    with pytest.raises(InvalidNoteError, match="title"):
        new_note(uuid4(), title, "", now=T0)


def test_body_has_a_maximum() -> None:
    with pytest.raises(InvalidNoteError, match="body"):
        new_note(uuid4(), "t", "x" * 10_001, now=T0)


def test_edit_updates_and_keeps_identity() -> None:
    note = new_note(uuid4(), "a", "b", now=T0)
    edited = edit(note, "c", "d", now=T1)
    assert (edited.id, edited.title, edited.body, edited.created_at, edited.updated_at) == (
        note.id,
        "c",
        "d",
        T0,
        T1,
    )


def test_archived_notes_cannot_be_edited_and_archiving_is_idempotent() -> None:
    archived = archive(new_note(uuid4(), "a", "", now=T0), now=T1)
    assert archived.archived
    assert archive(archived, now=T1 + timedelta(days=1)) is archived
    with pytest.raises(NoteArchivedError):
        edit(archived, "x", "", now=T1)


@given(st.text(min_size=1, max_size=TITLE_MAX).filter(lambda s: s.strip()))
def test_any_reasonable_title_is_accepted(title: str) -> None:
    assert new_note(uuid4(), title, "", now=T0).title == title.strip()
