"""A small server-rendered page (D-22): the browser target for the test-automation templates.

Plain HTML forms with POST/redirect/GET (and Django's CSRF token), so it works without JavaScript and is easy to
drive with Playwright or Robot Framework.
"""

from __future__ import annotations

from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from . import services
from .domain import NoteError


@require_GET
def index(request: HttpRequest) -> HttpResponse:
    context = {
        "notes": services.list_notes(limit=50),
        "error": request.GET.get("error", ""),
        "service": settings.APP.service_name,
    }
    return render(request, "notes/index.html", context)


@require_POST
def create(request: HttpRequest) -> HttpResponseRedirect:
    try:
        services.create(request.POST.get("title", ""), request.POST.get("body", ""))
    except NoteError as exc:
        return HttpResponseRedirect("/?" + urlencode({"error": str(exc)}))
    return HttpResponseRedirect("/")


@require_POST
def archive(request: HttpRequest, note_id: UUID) -> HttpResponseRedirect:
    try:
        services.archive(note_id)
    except services.NoteNotFoundError as exc:
        raise Http404(str(exc)) from exc
    return HttpResponseRedirect("/")
