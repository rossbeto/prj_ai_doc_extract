"""Settings for ``local`` (a developer laptop): debug pages, plain HTTP."""

from prj_ai_doc_extract.settings.base import *  # noqa: F403 - Django settings modules layer by star import
from prj_ai_doc_extract.settings.base import APP

ALLOWED_HOSTS = APP.hosts or ["127.0.0.1", "localhost"]
