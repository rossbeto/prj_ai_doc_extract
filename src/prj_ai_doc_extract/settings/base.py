"""Django settings shared by every environment. Values come from the typed settings (config/app.py), which read
config/<APP_ENV>.env and the environment; the per-environment modules (local, ci, stg, prod) change only what
differs. ``manage.py``, ``asgi.py`` and ``celery.py`` pick ``prj_ai_doc_extract.settings.<APP_ENV>``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import django_stubs_ext

from prj_ai_doc_extract.config.app import get_settings
from prj_ai_doc_extract.config.logging import configure_logging

django_stubs_ext.monkeypatch()  # generic admin/queryset classes, as the type checkers see them
APP = get_settings()
APP.require_secrets()
configure_logging(
    level=APP.log_level,
    fmt=APP.log_format,
    env=APP.app_env,
    service=APP.service_name,
    version=APP.version,
)

BASE_DIR = Path(__file__).resolve().parents[1]
SECRET_KEY = APP.django_secret_key
DEBUG = APP.debug
ALLOWED_HOSTS = APP.hosts
CSRF_TRUSTED_ORIGINS = APP.trusted_origins

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "prj_ai_doc_extract.core",
    "prj_ai_doc_extract.notes",
    "prj_ai_doc_extract.jobs",
    "prj_ai_doc_extract.extraction",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "prj_ai_doc_extract.core.middleware.AccessLogMiddleware",
]

ROOT_URLCONF = "prj_ai_doc_extract.urls"
ASGI_APPLICATION = "prj_ai_doc_extract.asgi.application"
TEMPLATES: list[dict[str, Any]] = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES: dict[str, dict[str, Any]] = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": APP.db_host,
        "PORT": APP.db_port,
        "NAME": APP.db_name,
        "USER": APP.db_user,
        "PASSWORD": APP.secret("db_password") or "",
        "CONN_MAX_AGE": APP.db_conn_max_age,
        "CONN_HEALTH_CHECKS": True,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

STATIC_URL = "static/"
# Relative to the working directory (the project root, or /app in the image), like config/.
STATIC_ROOT = Path(os.environ.get("APP_STATIC_ROOT", "staticfiles")).resolve()
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Django's own loggers go through structlog's stderr output (JSON when deployed).
LOGGING: dict[str, Any] = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": APP.log_level},
    "loggers": {"django.server": {"level": "WARNING"}},
}

# Job/JobItem (jobs/): which executor runs the items, and how long a claimed item stays leased to its worker.
JOB_EXECUTOR = APP.job_executor
JOB_LEASE_SECONDS = APP.job_lease_seconds

CELERY_BROKER_URL = APP.broker_url
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# Re-send items whose message may have been lost (jobs.services.stale_item_ids).
CELERY_BEAT_SCHEDULE = {"jobs-requeue-stale": {"task": "jobs.requeue_stale", "schedule": 60.0}}
