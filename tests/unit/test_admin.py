from __future__ import annotations

from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client

from prj_ai_doc_extract.jobs import services
from prj_ai_doc_extract.jobs.models import Job

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin(client: Client) -> Client:
    user = User.objects.create_superuser("admin", "admin@example.com", "pw")
    client.force_login(user)
    return client


def test_job_pages(admin: Client, test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 2})
    listing = admin.get("/admin/jobs/job/").content.decode()
    assert "0%" in listing
    assert admin.get(f"/admin/jobs/job/{job.pk}/change/").status_code == 200
    assert admin.get("/admin/jobs/job/add/").status_code == 403
    assert admin.get("/admin/notes/noterecord/").status_code == 200


def test_cancel_and_retry_actions(admin: Client, test_kinds: Any) -> None:
    job, _ = services.create_job("t.ok", {"count": 2})
    url = "/admin/jobs/job/"
    response = admin.post(url, {"action": "cancel", "_selected_action": [str(job.pk)]}, follow=True)
    assert "1 job(s) updated" in response.content.decode()
    assert Job.objects.get().status == "cancelled"
    response = admin.post(
        url, {"action": "retry_failed", "_selected_action": [str(job.pk)]}, follow=True
    )
    assert "only failed or partially failed jobs" in response.content.decode()
