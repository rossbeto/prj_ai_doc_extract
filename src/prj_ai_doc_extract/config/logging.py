"""structlog set-up: readable console output locally, JSON in deployed environments.

Every line carries ``env``, ``service`` and ``version`` (masterplan §4.2).
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence

import structlog


def configure_logging(
    *,
    level: str,
    fmt: str,
    env: str,
    service: str,
    version: str,
    extra_processors: Sequence[structlog.typing.Processor] = (),
) -> None:
    """``extra_processors`` run before rendering (for example, adding the current trace id)."""
    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)
    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        timestamper,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        *extra_processors,
    ]
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if fmt == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[*shared, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping()[level]),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=False,
    )
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(env=env, service=service, version=version)
