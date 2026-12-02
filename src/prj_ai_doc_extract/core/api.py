"""The JSON API (Django Ninja) with RFC 9457 problem details for every error."""

from __future__ import annotations

import json
from typing import Any

import structlog
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from ninja import NinjaAPI
from ninja.errors import HttpError, ValidationError

from prj_ai_doc_extract.extraction.api import router as extraction_router
from prj_ai_doc_extract.jobs.api import router as jobs_router
from prj_ai_doc_extract.jobs.domain import JobError
from prj_ai_doc_extract.jobs.services import InvalidJobError, JobNotFoundError
from prj_ai_doc_extract.notes.api import router as notes_router
from prj_ai_doc_extract.notes.domain import InvalidNoteError, NoteArchivedError
from prj_ai_doc_extract.notes.services import NoteNotFoundError

MEDIA_TYPE = "application/problem+json"
TYPE_BASE = "https://problems.example.com/"

api = NinjaAPI(
    title=settings.APP.service_name,
    version=settings.APP.version,
    docs_url="docs" if settings.APP.docs_enabled else None,
    openapi_url="openapi.json" if settings.APP.docs_enabled else None,
    urls_namespace="api",
)
api.add_router("notes", notes_router)
api.add_router("jobs", jobs_router)
api.add_router("extraction", extraction_router)


def problem(status: int, title: str, detail: str | None = None, **extra: Any) -> HttpResponse:
    """An RFC 9457 problem response (``type`` defaults to about:blank)."""
    body: dict[str, Any] = {
        "type": extra.pop("type_", "about:blank"),
        "title": title,
        "status": status,
    }
    if detail:
        body["detail"] = detail
    body.update(extra)
    return HttpResponse(json.dumps(body), status=status, content_type=MEDIA_TYPE)


@api.exception_handler(NoteNotFoundError)
@api.exception_handler(JobNotFoundError)
def not_found(request: HttpRequest, exc: Exception) -> HttpResponse:
    return problem(404, "Not found", str(exc), type_=TYPE_BASE + "not-found")


@api.exception_handler(NoteArchivedError)
def archived(request: HttpRequest, exc: NoteArchivedError) -> HttpResponse:
    return problem(409, "Note is archived", str(exc), type_=TYPE_BASE + "note-archived")


@api.exception_handler(InvalidNoteError)
def invalid(request: HttpRequest, exc: InvalidNoteError) -> HttpResponse:
    return problem(422, "Invalid note", str(exc), type_=TYPE_BASE + "invalid-note")


@api.exception_handler(InvalidJobError)
def invalid_job(request: HttpRequest, exc: InvalidJobError) -> HttpResponse:
    return problem(422, "Invalid job", str(exc), type_=TYPE_BASE + "invalid-job")


@api.exception_handler(JobError)
def job_conflict(request: HttpRequest, exc: JobError) -> HttpResponse:
    return problem(409, "Job conflict", str(exc), type_=TYPE_BASE + "job-conflict")


@api.exception_handler(ValidationError)
def validation(request: HttpRequest, exc: ValidationError) -> HttpResponse:
    errors = [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors]
    return problem(422, "Request validation failed", type_=TYPE_BASE + "validation", errors=errors)


@api.exception_handler(HttpError)
def http_error(request: HttpRequest, exc: HttpError) -> HttpResponse:
    return problem(exc.status_code, str(exc))


@api.exception_handler(Exception)
def unexpected(request: HttpRequest, exc: Exception) -> HttpResponse:
    structlog.get_logger().exception("request.failed")
    return problem(500, "Internal Server Error", None if settings.APP.is_deployed else repr(exc))
