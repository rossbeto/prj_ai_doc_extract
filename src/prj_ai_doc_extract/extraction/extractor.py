"""One extraction: the PDF as a document block, structured output into ``Invoice`` (``messages.parse``).

With ``LLM_PROVIDER=local`` (D-90) a local server takes no PDF blocks and has no structured output: the text is
extracted with pypdf and the invoice comes back through ``local_structured`` (Ollama's ``format``, validated here)."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import anthropic
from pydantic import ValidationError
from pypdf import PdfReader

from prj_ai_doc_extract.llm.client import (
    LlmConfig,
    capabilities,
    check_stop,
    local_structured,
    usage_of,
)

from .schema import Invoice

PROMPT_VERSION = "extract.v1"


@cache
def system_prompt() -> str:
    return (Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md").read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class Result:
    invoice: Invoice | None
    error: str = ""
    cost_usd: float = 0.0


def content_for(filename: str, data: bytes) -> list[dict[str, Any]]:
    if filename.lower().endswith(".pdf"):
        document: dict[str, Any] = {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.b64encode(data).decode(),
            },
        }
    else:
        document = {
            "type": "document",
            "source": {
                "type": "text",
                "media_type": "text/plain",
                "data": data.decode("utf-8", "replace"),
            },
        }
    return [document, {"type": "text", "text": "Extract this invoice."}]


def text_of(filename: str, data: bytes) -> str:
    """The document as plain text (the local path): pypdf per page for a PDF, the bytes as UTF-8 otherwise."""
    if filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join(
            f"--- page {i} ---\n{page.extract_text() or ''}"
            for i, page in enumerate(reader.pages, 1)
        )
    return data.decode("utf-8", "replace")


def extract_local(config: LlmConfig, filename: str, data: bytes) -> Result:
    prompt = f"<document>\n{text_of(filename, data)}\n</document>\n\nExtract this invoice."
    answer = local_structured(
        config, system=system_prompt(), prompt=prompt, output=Invoice, purpose="extract"
    )
    return Result(answer.value, answer.error)


def request_params(config: LlmConfig, filename: str, data: bytes) -> dict[str, Any]:
    return {
        "model": config.model_id,
        "max_tokens": config.max_tokens,
        "output_config": {"effort": config.effort},
        "thinking": {"type": "adaptive"},
        "system": system_prompt(),
        "messages": [{"role": "user", "content": content_for(filename, data)}],
    }


def extract(client: anthropic.Anthropic, config: LlmConfig, filename: str, data: bytes) -> Result:
    if not capabilities(config).structured_output:
        return extract_local(config, filename, data)
    response = client.messages.parse(
        **request_params(config, filename, data), output_format=Invoice
    )
    check_stop(response)
    usage = usage_of(response, purpose="extract")
    if response.parsed_output is None:
        return Result(None, "the model returned no invoice", usage.cost_usd)
    return Result(response.parsed_output, "", usage.cost_usd)


def parse_text(text: str) -> Result:
    """For batch results: the JSON text of a structured output → Invoice."""
    try:
        return Result(Invoice.model_validate_json(text))
    except ValidationError as exc:
        return Result(None, f"invalid structured output: {exc.error_count()} errors")
