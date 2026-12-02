"""The example job kind ``notes.archive_old``: archive every active note not updated for ``days`` days.

One item per note. Archiving is idempotent in the domain, so running an item twice is harmless.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from prj_ai_doc_extract.jobs.domain import RetryPolicy
from prj_ai_doc_extract.jobs.registry import ItemHandler, Json, PermanentError, register
from prj_ai_doc_extract.notes import services

KIND = "notes.archive_old"


def plan(params: Mapping[str, Any]) -> Sequence[Json]:
    days = params.get("days", 30)
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        raise PermanentError("params.days must be a non-negative integer")
    return [{"note_id": str(note_id)} for note_id in services.ids_older_than(days)]


def handle(payload: Mapping[str, Any]) -> Json:
    try:
        note = services.archive(UUID(str(payload["note_id"])))
    except services.NoteNotFoundError as exc:
        raise PermanentError(str(exc)) from exc
    return {"archived": note.archived}


def register_kinds() -> None:
    register(ItemHandler(KIND, plan=plan, handle=handle, policy=RetryPolicy(max_attempts=3)))
