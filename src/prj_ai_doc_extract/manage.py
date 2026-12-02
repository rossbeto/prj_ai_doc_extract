"""Django's management commands: ``python -m prj_ai_doc_extract.manage <command>`` (the image has no manage.py)."""

from __future__ import annotations

import sys

from prj_ai_doc_extract.config.django import use_environment_settings


def main(argv: list[str] | None = None) -> None:
    from django.core.management import execute_from_command_line  # noqa: PLC0415 - after the settings choice

    use_environment_settings()
    execute_from_command_line(argv or sys.argv)


if __name__ == "__main__":
    main()
