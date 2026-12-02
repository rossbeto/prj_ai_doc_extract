"""``/api/v1/notes``: HTTP in, use case call, HTTP out. Errors become problem details in ``core.api``."""

from __future__ import annotations

from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema, Status

from . import services
from .domain import Note
from .schemas import NoteIn, NoteOut

router = Router(tags=["notes"])


class Page(Schema):
    limit: int = 20
    offset: int = 0
    include_archived: bool = False


@router.post("", response={201: NoteOut})
def create_note(request: HttpRequest, body: NoteIn) -> Status[Note]:
    return Status(201, services.create(body.title, body.body))


@router.get("", response=list[NoteOut])
def list_notes(request: HttpRequest, page: Query[Page]) -> list[Note]:
    return list(
        services.list_notes(
            limit=page.limit, offset=page.offset, include_archived=page.include_archived
        )
    )


@router.get("/{note_id}", response=NoteOut)
def get_note(request: HttpRequest, note_id: UUID) -> Note:
    return services.get(note_id)


@router.put("/{note_id}", response=NoteOut)
def update_note(request: HttpRequest, note_id: UUID, body: NoteIn) -> Note:
    return services.update(note_id, body.title, body.body)


@router.post("/{note_id}/archive", response=NoteOut)
def archive_note(request: HttpRequest, note_id: UUID) -> Note:
    return services.archive(note_id)
