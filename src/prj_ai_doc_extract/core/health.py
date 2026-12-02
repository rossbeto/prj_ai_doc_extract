"""Liveness and readiness (masterplan §4.2)."""

from __future__ import annotations

from django.conf import settings
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def healthz(_: HttpRequest) -> JsonResponse:
    """Liveness: the process is up. No dependencies are checked."""
    return JsonResponse({"status": "ok", "version": settings.APP.version})


@require_GET
def readyz(_: HttpRequest) -> JsonResponse:
    """Readiness: the database and the broker answer."""
    try:
        check_dependencies()
    except Exception as exc:  # any failure means "not ready"
        return JsonResponse({"status": "unavailable", "reason": type(exc).__name__}, status=503)
    return JsonResponse({"status": "ready"})


def check_dependencies() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    check_broker()


def check_broker() -> None:
    from prj_ai_doc_extract.celery import app  # noqa: PLC0415 - the web process needs it only here

    with app.connection_for_write() as broker:
        broker.ensure_connection(max_retries=1, timeout=2)
