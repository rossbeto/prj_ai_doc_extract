"""``/api/v1/jobs``: create (``Idempotency-Key``), read, list items, cancel, retry failed items."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from django.http import HttpRequest, HttpResponse
from ninja import Query, Router, Status
from ninja.params import functions as param

from . import services
from .models import Job, JobItem
from .schemas import ItemFilter, ItemOut, JobIn, JobOut

router = Router(tags=["jobs"])


@router.post("", response={201: JobOut, 200: JobOut})
def create_job(
    request: HttpRequest,
    response: HttpResponse,
    body: JobIn,
    idempotency_key: Annotated[
        str | None, param.Header(alias="Idempotency-Key", max_length=200)
    ] = None,
) -> Status[Job]:
    user = getattr(request, "user", None)
    created_by = user.get_username() if user is not None and user.is_authenticated else ""
    job, created = services.create_job(
        body.kind, body.params, idempotency_key=idempotency_key, created_by=created_by
    )
    response["Location"] = f"/api/v1/jobs/{job.pk}"
    return Status(201 if created else 200, job)


@router.get("", response=list[JobOut])
def list_jobs(request: HttpRequest, limit: int = 20, offset: int = 0) -> list[Job]:
    return services.list_jobs(limit=limit, offset=offset)


@router.get("/{job_id}", response=JobOut)
def get_job(request: HttpRequest, job_id: UUID) -> Job:
    return services.get_job(job_id)


@router.get("/{job_id}/items", response=list[ItemOut])
def list_items(request: HttpRequest, job_id: UUID, filters: Query[ItemFilter]) -> list[JobItem]:
    status = filters.status.value if filters.status else None
    return services.list_items(job_id, status=status, limit=filters.limit, offset=filters.offset)


@router.post("/{job_id}/cancel", response=JobOut)
def cancel_job(request: HttpRequest, job_id: UUID) -> Job:
    return services.cancel_job(job_id)


@router.post("/{job_id}/retry", response=JobOut)
def retry_job(request: HttpRequest, job_id: UUID) -> Job:
    return services.retry_failed(job_id)
