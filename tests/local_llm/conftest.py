"""Opt-in tests against a real model server on this machine (D-90): ``make test-local-llm``.

Not part of ``make test`` / ``make ci``: they need a running server (``ollama serve`` + ``ollama pull qwen3:8b``) and
take tens of seconds per request on a CPU. Skipped unless ``RUN_LOCAL_LLM=1``, and skipped (not failed) when the
server can't be reached."""

from __future__ import annotations

import os

import httpx2
import pytest

from prj_ai_doc_extract.llm.client import LlmConfig

BASE_URL = os.environ.get("LLM_LOCAL_BASE_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("LLM_LOCAL_MODEL", "qwen3:8b")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "local_llm: calls a model server on this machine; run with make test-local-llm"
    )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("RUN_LOCAL_LLM") == "1":
        return
    skip = pytest.mark.skip(reason="opt-in: RUN_LOCAL_LLM=1 (make test-local-llm)")
    for item in items:
        if "local_llm" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def local_config() -> LlmConfig:
    try:
        httpx2.get(f"{BASE_URL}/", timeout=3)
    except httpx2.TransportError:
        pytest.skip(f"no model server at {BASE_URL}")
    return LlmConfig(provider="local", mode="live", local_base_url=BASE_URL, local_model=MODEL)
