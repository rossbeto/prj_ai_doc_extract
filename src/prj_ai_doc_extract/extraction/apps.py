from django.apps import AppConfig


class ExtractionConfig(AppConfig):
    name = "prj_ai_doc_extract.extraction"
    label = "extraction"

    def ready(self) -> None:
        from .jobs import register_kinds  # noqa: PLC0415 - models must be loaded first

        register_kinds()
