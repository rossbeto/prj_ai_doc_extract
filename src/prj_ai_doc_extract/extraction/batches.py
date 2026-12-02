"""Bulk extraction with Message Batches (half price, results within 24 h): submit, then collect when ended.

Batches have no server-side refusal fallback; results arrive in any order and are keyed by ``custom_id``.
A local model has none (D-90): bulk runs then go item by item through the job queue.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import anthropic

from prj_ai_doc_extract.llm.client import LlmConfig, LocalProviderError, capabilities

from . import extractor, services
from .models import Upload
from .schema import Invoice


def submit(client: anthropic.Anthropic, config: LlmConfig, uploads: Sequence[Upload]) -> str:
    if not capabilities(config).batches:
        raise LocalProviderError(
            f"Message Batches are not available with LLM_PROVIDER={config.provider}: start a job instead"
        )
    requests: list[dict[str, Any]] = []
    for upload in uploads:
        params = extractor.request_params(config, upload.filename, bytes(upload.content))
        params["output_config"] = {
            **params["output_config"],
            "format": {"type": "json_schema", "schema": Invoice.model_json_schema()},
        }
        requests.append({"custom_id": str(upload.pk), "params": params})
    batch = client.messages.batches.create(requests=requests)  # type: ignore[arg-type]
    return str(batch.id)


def collect(client: anthropic.Anthropic, config: LlmConfig, batch_id: str) -> int | None:
    """Store every result once the batch has ended; ``None`` while it is still processing."""
    if client.messages.batches.retrieve(batch_id).processing_status != "ended":
        return None
    stored = 0
    for entry in client.messages.batches.results(batch_id):
        if entry.result.type == "succeeded":
            text = next((b.text for b in entry.result.message.content if b.type == "text"), "")
            result = extractor.parse_text(text)
        else:
            result = extractor.Result(None, f"batch request {entry.result.type}")
        services.store(entry.custom_id, result, model=config.model, batch_id=batch_id)  # type: ignore[arg-type]
        stored += 1
    return stored
