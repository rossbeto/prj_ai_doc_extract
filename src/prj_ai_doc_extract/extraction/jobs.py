"""The job kind ``extract.documents``: one item per upload; handlers are idempotent (update_or_create)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from prj_ai_doc_extract.jobs.domain import RetryPolicy
from prj_ai_doc_extract.jobs.registry import ItemHandler, Json, PermanentError, register
from prj_ai_doc_extract.llm.client import RefusalError

from . import clients, extractor, services
from .models import Upload


def plan(params: Mapping[str, Any]) -> Sequence[Json]:
    ids = params.get("upload_ids")
    if not isinstance(ids, list) or not ids:
        raise PermanentError("params.upload_ids must be a non-empty list")
    return [{"upload_id": str(i)} for i in ids]


def handle(payload: Mapping[str, Any]) -> Json:
    upload = Upload.objects.filter(pk=UUID(str(payload["upload_id"]))).first()
    if upload is None:
        raise PermanentError(f"upload {payload['upload_id']} does not exist")
    try:
        result = extractor.extract(
            clients.client(), clients.config(), upload.filename, bytes(upload.content)
        )
    except RefusalError as exc:
        raise PermanentError(str(exc)) from exc
    extraction = services.store(upload.pk, result, model=clients.config().model)
    return {"status": extraction.status}


def register_kinds() -> None:
    register(
        ItemHandler(
            services.KIND,
            plan=plan,
            handle=handle,
            policy=RetryPolicy(max_attempts=3, base_seconds=5),
        )
    )
