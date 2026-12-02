"""Settings for ``prod``."""

from prj_ai_doc_extract.settings.deployed import *  # noqa: F403

SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
