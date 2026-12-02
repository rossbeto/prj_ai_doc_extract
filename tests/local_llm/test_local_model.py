"""One real request per model path against the local server (opt-in, see conftest.py). They prove the wiring and
the shapes, not answer quality: an 8B model is far weaker than Claude."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from prj_ai_doc_extract.llm.client import (
    LlmConfig,
    check_stop,
    local_structured,
    make_client,
    request_options,
)

pytestmark = pytest.mark.local_llm  # the whole run is time-boxed by make test-local-llm


class Colour(BaseModel):
    name: str


def test_a_plain_message(local_config: LlmConfig) -> None:
    response = make_client(local_config).messages.create(
        **request_options(local_config),
        messages=[{"role": "user", "content": "Say hello in one word."}],
    )
    check_stop(response)
    assert any(block.type == "text" and block.text.strip() for block in response.content)


def test_structured_output(local_config: LlmConfig) -> None:
    answer = local_structured(
        local_config,
        system="Answer in JSON.",
        prompt="What colour is the sky on a clear day?",
        output=Colour,
        purpose="local-test",
    )
    assert answer.value is not None, answer.error


def test_an_invoice_from_text(local_config: LlmConfig) -> None:
    from prj_ai_doc_extract.extraction import extractor  # noqa: PLC0415

    text = b"ACME OY - Invoice INV-1042 - 2026-01-15\n3 x Widgets at 50.00 EUR\nTotal 150.00 EUR"
    result = extractor.extract_local(local_config, "invoice.txt", text)
    assert result.invoice is not None, result.error
    print(result.invoice)
