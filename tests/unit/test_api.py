"""The JSON API end to end through Django (URLs, middleware, Ninja, problem details), on SQLite."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from django.test import Client

from tests.conftest import OnCommit, old_note

pytestmark = pytest.mark.django_db
PROBLEM = "application/problem+json"


def post(client: Client, url: str, body: dict[str, Any], **headers: str) -> Any:
    return client.post(url, body, content_type="application/json", headers=headers)


def test_notes_crud(client: Client) -> None:
    created = post(client, "/api/v1/notes", {"title": " First ", "body": "b"})
    assert created.status_code == 201
    note = created.json()
    assert note["title"] == "First"
    url = f"/api/v1/notes/{note['id']}"
    assert client.get(url).json()["body"] == "b"
    updated = client.put(url, {"title": "Second", "body": ""}, content_type="application/json")
    assert updated.json()["title"] == "Second"
    assert client.post(f"{url}/archive").json()["archived"] is True
    assert client.get("/api/v1/notes").json() == []
    assert len(client.get("/api/v1/notes?include_archived=true").json()) == 1


def test_note_problems(client: Client) -> None:
    missing = client.get(f"/api/v1/notes/{uuid4()}")
    assert (missing.status_code, missing["Content-Type"]) == (404, PROBLEM)
    assert missing.json()["type"].endswith("/not-found")

    note = post(client, "/api/v1/notes", {"title": "t"}).json()
    client.post(f"/api/v1/notes/{note['id']}/archive")
    archived = client.put(
        f"/api/v1/notes/{note['id']}", {"title": "x"}, content_type="application/json"
    )
    assert archived.status_code == 409

    blank = client.put(
        f"/api/v1/notes/{post(client, '/api/v1/notes', {'title': 't'}).json()['id']}",
        {"title": "  "},
        content_type="application/json",
    )
    assert (blank.status_code, blank.json()["title"]) == (422, "Invalid note")

    invalid = post(client, "/api/v1/notes", {"title": ""})
    assert (invalid.status_code, invalid["Content-Type"]) == (422, PROBLEM)
    assert invalid.json()["errors"][0]["loc"][-1] == "title"


def test_create_a_job_and_follow_it(client: Client, run_on_commit: OnCommit) -> None:
    old_note(40)
    old_note(35)
    old_note(1)
    with run_on_commit():
        created = post(
            client,
            "/api/v1/jobs",
            {"kind": "notes.archive_old", "params": {"days": 30}},
            **{"Idempotency-Key": "a1"},
        )
    assert created.status_code == 201
    job = created.json()
    assert created["Location"] == f"/api/v1/jobs/{job['id']}"

    current = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (current["status"], current["total"], current["succeeded"], current["progress"]) == (
        "succeeded",
        2,
        2,
        100,
    )
    items = client.get(f"/api/v1/jobs/{job['id']}/items?status=succeeded").json()
    assert [i["result"] for i in items] == [{"archived": True}, {"archived": True}]
    assert len(client.get("/api/v1/notes").json()) == 1
    assert client.get("/api/v1/jobs").json()[0]["id"] == job["id"]

    again = post(
        client,
        "/api/v1/jobs",
        {"kind": "notes.archive_old", "params": {"days": 30}},
        **{"Idempotency-Key": "a1"},
    )
    assert (again.status_code, again.json()["id"]) == (200, job["id"])
    conflict = post(
        client,
        "/api/v1/jobs",
        {"kind": "notes.archive_old", "params": {"days": 5}},
        **{"Idempotency-Key": "a1"},
    )
    assert (conflict.status_code, conflict.json()["title"]) == (409, "Job conflict")


def test_job_problems(client: Client, test_kinds: Any) -> None:
    unknown = post(client, "/api/v1/jobs", {"kind": "nope"})
    assert (unknown.status_code, unknown.json()["title"]) == (422, "Invalid job")
    bad_days = post(client, "/api/v1/jobs", {"kind": "notes.archive_old", "params": {"days": "x"}})
    assert bad_days.status_code == 422
    assert client.get(f"/api/v1/jobs/{uuid4()}").status_code == 404
    bad_status = client.get(f"/api/v1/jobs/{uuid4()}/items?status=weird")
    assert bad_status.status_code == 422

    job = post(client, "/api/v1/jobs", {"kind": "t.ok", "params": {"count": 2}}).json()
    cancelled = client.post(f"/api/v1/jobs/{job['id']}/cancel")
    assert (cancelled.status_code, cancelled.json()["status"]) == (200, "cancelled")
    retry = client.post(f"/api/v1/jobs/{job['id']}/retry")
    assert (retry.status_code, retry["Content-Type"]) == (409, PROBLEM)


def test_retry_through_the_api(client: Client, test_kinds: Any, run_on_commit: OnCommit) -> None:
    with run_on_commit():
        job = post(client, "/api/v1/jobs", {"kind": "t.odd_fails", "params": {"count": 2}}).json()
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "partially_failed"
    with run_on_commit():
        assert client.post(f"/api/v1/jobs/{job['id']}/retry").json()["status"] == "running"
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "partially_failed"


def test_unexpected_errors_are_problems_without_details_when_deployed(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    from prj_ai_doc_extract.notes import services  # noqa: PLC0415

    def explode(*_: Any, **__: Any) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(services, "list_notes", explode)
    local = client.get("/api/v1/notes")
    assert (local.status_code, local.json()["title"]) == (500, "Internal Server Error")
    assert "secret detail" in local.json()["detail"]
    from prj_ai_doc_extract.config.app import Settings  # noqa: PLC0415

    monkeypatch.setattr(Settings, "is_deployed", property(lambda _: True))
    assert "detail" not in client.get("/api/v1/notes").json()


def test_openapi_is_served_when_docs_are_enabled(client: Client) -> None:
    assert client.get("/api/v1/openapi.json").json()["info"]["title"] == "prj-ai-doc-extract"
