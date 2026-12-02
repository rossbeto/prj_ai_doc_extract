"""ASGI entry point: ``uvicorn prj_ai_doc_extract.asgi:application``."""

from django.core.asgi import get_asgi_application

from prj_ai_doc_extract.config.django import use_environment_settings

use_environment_settings()
application = get_asgi_application()
