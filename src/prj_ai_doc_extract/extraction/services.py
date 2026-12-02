"""Use cases: upload, extract (one job item per upload), store with the review decision, review."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from prj_ai_doc_extract.jobs import services as jobs
from prj_ai_doc_extract.jobs.models import Job

from . import rules
from .extractor import Result
from .models import Extraction, Upload

KIND = "extract.documents"


def upload(filename: str, content: bytes) -> Upload:
    return Upload.objects.create(filename=filename, content=content)


def start_extraction(upload_ids: Sequence[UUID], *, created_by: str = "") -> Job:
    job, _ = jobs.create_job(
        KIND, {"upload_ids": [str(u) for u in upload_ids]}, created_by=created_by
    )
    return job


@transaction.atomic
def store(upload_id: UUID, result: Result, *, model: str, batch_id: str = "") -> Extraction:
    found = (
        rules.issues(result.invoice, today=timezone.localdate())
        if result.invoice
        else [result.error]
    )
    if result.invoice is None:
        status = Extraction.Status.FAILED
    elif rules.needs_review(
        result.invoice, found, min_confidence=settings.APP.review_min_confidence
    ):
        status = Extraction.Status.NEEDS_REVIEW
    else:
        status = Extraction.Status.AUTO_APPROVED
    extraction, _ = Extraction.objects.update_or_create(
        upload_id=upload_id,
        defaults={
            "status": status,
            "data": result.invoice.model_dump(mode="json") if result.invoice else None,
            "issues": found,
            "confidence": result.invoice.confidence if result.invoice else 0.0,
            "model": model,
            "cost_usd": result.cost_usd,
            "batch_id": batch_id,
        },
    )
    return extraction


def review(extraction_id: int, *, approve: bool, reviewer: str) -> Extraction:
    extraction = Extraction.objects.get(pk=extraction_id)
    extraction.status = Extraction.Status.APPROVED if approve else Extraction.Status.REJECTED
    extraction.reviewed_by = reviewer
    extraction.save(update_fields=["status", "reviewed_by", "updated_at"])
    return extraction
