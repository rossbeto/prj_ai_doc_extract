from django.apps import AppConfig


class NotesConfig(AppConfig):
    name = "prj_ai_doc_extract.notes"
    label = "notes"

    def ready(self) -> None:
        from .jobs import register_kinds  # noqa: PLC0415 - models must be loaded first

        register_kinds()
