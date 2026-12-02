"""The process-wide model client for this stage (tests replace it)."""

from __future__ import annotations

from functools import cache

import anthropic
from django.conf import settings

from prj_ai_doc_extract.llm.client import LlmConfig, make_client


def config() -> LlmConfig:
    llm: LlmConfig = settings.APP.llm
    return llm


@cache
def client() -> anthropic.Anthropic:
    return make_client(config())
