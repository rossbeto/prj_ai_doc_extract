"""``/api/v1/extraction``: upload documents (→ a job), read an extraction."""

from __future__ import annotations

from uuid import UUID

from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import File, Router, Schema, Status
from ninja.files import UploadedFile

from . import services
from .models import Extraction

router = Router(tags=["extraction"])
MAX_BYTES = 20 * 1024 * 1024


class StartedOut(Schema):
    job_id: UUID
    upload_ids: list[UUID]


class ExtractionOut(Schema):
    status: str
    data: dict[str, object] | None
    issues: list[str]
    confidence: float


@router.post("/uploads", response={202: StartedOut})
def upload(request: HttpRequest, files: File[list[UploadedFile]]) -> Status[StartedOut]:
    uploads = [services.upload(f.name or "upload", f.read(MAX_BYTES)) for f in files]
    job = services.start_extraction([u.pk for u in uploads])
    return Status(202, StartedOut(job_id=job.pk, upload_ids=[u.pk for u in uploads]))


@router.get("/uploads/{upload_id}", response=ExtractionOut)
def extraction(request: HttpRequest, upload_id: UUID) -> Extraction:
    return get_object_or_404(Extraction, upload_id=upload_id)
