from __future__ import annotations

from uuid import uuid4

import pytest
from django.test import Client
from structlog.testing import capture_logs

from prj_ai_doc_extract.core import health
from prj_ai_doc_extract.notes.models import NoteRecord

pytestmark = pytest.mark.django_db


def test_liveness(client: Client) -> None:
    response = client.get("/healthz")
    assert response.json() == {"status": "ok", "version": "dev"}


def test_readiness(client: Client, broker_ok: None) -> None:
    assert client.get("/readyz").json() == {"status": "ready"}


def test_not_ready_when_a_dependency_fails(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    def down() -> None:
        raise ConnectionError("down")

    monkeypatch.setattr(health, "check_dependencies", down)
    response = client.get("/readyz")
    assert (response.status_code, response.json()) == (
        503,
        {"status": "unavailable", "reason": "ConnectionError"},
    )


@pytest.fixture
def broker_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "check_broker", lambda: None)


def test_the_page_lists_notes_and_adds_one(client: Client) -> None:
    assert "No notes yet." in client.get("/").content.decode()
    response = client.post("/ui/notes", {"title": "From the form", "body": ""})
    assert (response.status_code, response["Location"]) == (302, "/")
    page = client.get("/").content.decode()
    assert "From the form" in page
    assert "csrfmiddlewaretoken" in page


def test_the_page_shows_a_rule_violation(client: Client) -> None:
    response = client.post("/ui/notes", {"title": " "})
    assert response["Location"].startswith("/?error=")
    assert "title must be" in client.get(response["Location"]).content.decode()


def test_archive_from_the_page(client: Client) -> None:
    client.post("/ui/notes", {"title": "x"})
    note = NoteRecord.objects.get()
    assert client.post(f"/ui/notes/{note.pk}/archive").status_code == 302
    note.refresh_from_db()
    assert note.archived
    assert client.post(f"/ui/notes/{uuid4()}/archive").status_code == 404


def test_forms_need_the_csrf_token() -> None:
    strict = Client(enforce_csrf_checks=True)
    assert strict.post("/ui/notes", {"title": "x"}).status_code == 403


def test_requests_are_logged_but_health_checks_are_not(client: Client) -> None:
    with capture_logs() as logs:
        client.get("/healthz")
        client.get("/api/v1/notes")
    requests = [e for e in logs if e["event"] == "http.request"]
    assert [(e["method"], e["path"], e["status"]) for e in requests] == [
        ("GET", "/api/v1/notes", 200)
    ]
