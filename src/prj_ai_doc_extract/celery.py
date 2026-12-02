"""The Celery application (job_executor=celery): ``celery -A prj_ai_doc_extract worker``."""

from celery import Celery

from prj_ai_doc_extract.config.django import use_environment_settings

use_environment_settings()
app = Celery("prj_ai_doc_extract")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(["prj_ai_doc_extract.jobs"])
