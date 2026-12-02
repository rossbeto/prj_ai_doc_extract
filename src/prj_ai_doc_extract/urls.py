"""URLs: health, the JSON API (Ninja), the HTML page, the admin."""

from django.contrib import admin
from django.urls import path

from prj_ai_doc_extract.core import health
from prj_ai_doc_extract.core.api import api
from prj_ai_doc_extract.notes import views as notes_views

urlpatterns = [
    path("healthz", health.healthz),
    path("readyz", health.readyz),
    path("api/v1/", api.urls),
    path("admin/", admin.site.urls),
    path("", notes_views.index, name="index"),
    path("ui/notes", notes_views.create, name="notes-create"),
    path("ui/notes/<uuid:note_id>/archive", notes_views.archive, name="notes-archive"),
]
