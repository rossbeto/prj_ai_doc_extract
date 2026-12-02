"""Use cases for notes: load the record, let the domain decide, store the result."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone

from . import domain
from .domain import Note
from .models import NoteRecord

MAX_PAGE = 100
Clock = Callable[[], datetime]


class NoteNotFoundError(Exception):
    def __init__(self, note_id: UUID) -> None:
        super().__init__(f"note {note_id} does not exist")
        self.note_id = note_id


def _record(note_id: UUID, *, lock: bool = False) -> NoteRecord:
    query = NoteRecord.objects.select_for_update() if lock else NoteRecord.objects
    try:
        return query.get(pk=note_id)
    except NoteRecord.DoesNotExist:
        raise NoteNotFoundError(note_id) from None


def create(
    title: str, body: str, *, clock: Clock = timezone.now, new_id: Callable[[], UUID] = uuid4
) -> Note:
    note = domain.new_note(new_id(), title, body, now=clock())
    NoteRecord.from_domain(note).save(force_insert=True)
    return note


def get(note_id: UUID) -> Note:
    return _record(note_id).to_domain()


def list_notes(
    *, limit: int = 20, offset: int = 0, include_archived: bool = False
) -> Sequence[Note]:
    limit = max(1, min(limit, MAX_PAGE))
    query = (
        NoteRecord.objects.all() if include_archived else NoteRecord.objects.filter(archived=False)
    )
    return [r.to_domain() for r in query[max(0, offset) : max(0, offset) + limit]]


@transaction.atomic
def update(note_id: UUID, title: str, body: str, *, clock: Clock = timezone.now) -> Note:
    note = domain.edit(_record(note_id, lock=True).to_domain(), title, body, now=clock())
    NoteRecord.from_domain(note).save(force_update=True)
    return note


@transaction.atomic
def archive(note_id: UUID, *, clock: Clock = timezone.now) -> Note:
    note = domain.archive(_record(note_id, lock=True).to_domain(), now=clock())
    NoteRecord.from_domain(note).save(force_update=True)
    return note


def ids_older_than(days: int, *, clock: Clock = timezone.now) -> list[UUID]:
    """Active notes not updated for ``days`` days (the input of the ``notes.archive_old`` job)."""
    cutoff = clock() - timedelta(days=days)
    query = NoteRecord.objects.filter(archived=False, updated_at__lt=cutoff).order_by("created_at")
    return list(query.values_list("id", flat=True))
