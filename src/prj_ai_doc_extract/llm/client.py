"""The model client of an AI service: one place for provider, model, effort, replay, usage and refusals.

The model is configuration, never code (masterplan §2.5): ``LlmConfig`` comes from the stage's settings.
``mode=recorded`` puts a replay transport under the real SDK client, so ``ci`` runs the actual SDK code paths with
no network and no spend; ``mode=live`` calls the API (``stg``/``prod``, or a manual ``make eval-live``).

``provider=local`` (D-90) points the same SDK at a model server on this machine: Ollama (>= 0.14) or any server with
an Anthropic-compatible ``/v1/messages``. Chat, streaming and tools work through it; what a local server lacks
(citations, prompt caching, batches, PDF blocks, the refusal fallback) is switched off by ``capabilities()``, and
structured output goes through ``local_structured`` (Ollama's ``format: <schema>``, our own validation).
"""

from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import anthropic
import httpx2
import structlog
from pydantic import BaseModel, ValidationError

from .replay import CassetteTransport

Provider = Literal["anthropic", "bedrock", "local"]
Mode = Literal["live", "recorded", "record"]
LocalJson = Literal["ollama", "prompt"]
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Local defaults for a laptop CPU (the prj_collector measurements, D-90): an 8B model at 4-bit writes a few tokens
# per second, so thinking is off, the answer is capped, the timeout is long and the model stays loaded.
LOCAL_BASE_URL = "http://127.0.0.1:11434"
LOCAL_MODEL = "qwen3:8b"
LOCAL_KEEP_ALIVE = "30m"
_LOCAL_NAMES = frozenset({"localhost", "host.docker.internal", "host.containers.internal"})

# USD per million tokens: input, output, cache read (cache writes cost 1.25x input). Check the pricing page when
# you change models; the table only feeds the cost log line.
PRICES: dict[str, tuple[float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}


class LocalProviderError(RuntimeError):
    """The local provider can't do this: a non-local URL, a feature local servers lack, or no valid answer."""


class RefusalError(Exception):
    """The model declined (``stop_reason == "refusal"``) even after the server-side fallback."""

    def __init__(self, category: str | None, explanation: str | None) -> None:
        super().__init__(
            f"the model declined ({category or 'uncategorised'}): {explanation or ''}".strip()
        )
        self.category = category
        self.explanation = explanation


@dataclass(frozen=True, slots=True)
class LlmConfig:
    model: str = "claude-opus-5-5"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = 16000
    provider: Provider = "anthropic"
    mode: Mode = "recorded"
    cassette_dir: Path = Path("tests/cassettes")
    cassette: str = "default"
    aws_region: str = "eu-north-1"
    # provider=local only (D-90)
    local_base_url: str = LOCAL_BASE_URL
    local_model: str = LOCAL_MODEL
    local_max_tokens: int = 2048
    local_think: bool = False
    local_json: LocalJson = "ollama"
    local_timeout_s: float = 300.0
    local_keep_alive: str = LOCAL_KEEP_ALIVE
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def model_id(self) -> str:
        """Bedrock model ids carry the ``anthropic.`` prefix; a local server takes its own model name."""
        if self.provider == "local":
            return self.local_model
        return f"anthropic.{self.model}" if self.provider == "bedrock" else self.model


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What the provider supports beyond plain messages, streaming and tools. Code asks here, never the provider name."""

    citations: bool
    prompt_caching: bool
    structured_output: bool
    batches: bool
    pdf_documents: bool
    refusal_fallback: bool
    managed_agents: bool


def capabilities(config: LlmConfig) -> Capabilities:
    if config.provider == "local":
        return Capabilities(False, False, False, False, False, False, False)
    if config.provider == "bedrock":
        return Capabilities(
            True, True, True, True, True, False, False
        )  # as before D-90; check batches on Bedrock
    return Capabilities(True, True, True, True, True, True, True)


def is_local_url(url: str) -> bool:
    """Derived from the host, never declared: loopback, ``localhost``, the Docker host name or a private-range IP.
    No DNS lookup, so a public name can't pass by resolving to 127.0.0.1."""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    if host in _LOCAL_NAMES or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


def _cassette(config: LlmConfig) -> CassetteTransport:
    return CassetteTransport(
        config.cassette_dir / f"{config.cassette}.json", record=config.mode == "record"
    )


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float


def make_client(
    config: LlmConfig, *, transport: httpx2.BaseTransport | None = None
) -> anthropic.Anthropic:
    """The SDK client for the configured provider; recorded/record modes go through the cassette transport."""
    if transport is None and config.mode != "live":
        transport = _cassette(config)
    if config.provider == "local":
        return _local_client(config, transport)
    http_client = httpx2.Client(transport=transport, timeout=600) if transport is not None else None
    if config.provider == "bedrock":
        client: anthropic.Anthropic = anthropic.AnthropicBedrockMantle(  # type: ignore[assignment]
            aws_region=config.aws_region, http_client=http_client
        )
        return client
    if http_client is not None and config.mode == "recorded":
        return anthropic.Anthropic(api_key="recorded-mode", http_client=http_client)
    return (
        anthropic.Anthropic(http_client=http_client)
        if http_client is not None
        else anthropic.Anthropic()
    )


def _local_client(config: LlmConfig, transport: httpx2.BaseTransport | None) -> anthropic.Anthropic:
    """The SDK on the local server's Anthropic-compatible endpoint; the key is required by the SDK, ignored by Ollama."""
    if not is_local_url(config.local_base_url):
        raise LocalProviderError(
            f"LLM_LOCAL_BASE_URL {config.local_base_url!r} is not a local address"
        )
    http_client = (
        httpx2.Client(transport=transport, timeout=config.local_timeout_s)
        if transport is not None
        else None
    )
    return anthropic.Anthropic(
        base_url=config.local_base_url.rstrip("/"),
        api_key="local",
        timeout=config.local_timeout_s,
        max_retries=0,  # a slow local model must not be asked three times
        http_client=http_client,
    )


def request_options(config: LlmConfig) -> dict[str, Any]:
    """Model, budget, effort and adaptive thinking for ``client.beta.messages.create/stream``.

    On the Anthropic API a refusal is retried on a fallback model chosen by the server (``fallbacks="default"``);
    Bedrock has no server-side fallback (use the SDK's refusal middleware there if you need one).
    """
    if config.provider == "local":
        # No betas, no fallback, no effort; thinking is an explicit on/off (a local server doesn't enforce budgets).
        thinking: dict[str, Any] = (
            {"type": "enabled", "budget_tokens": 1024}
            if config.local_think
            else {"type": "disabled"}
        )
        # temperature is not an SDK argument (current models fix it); a local server still reads it from the body.
        return {
            "model": config.model_id,
            "max_tokens": config.local_max_tokens,
            "thinking": thinking,
            "extra_body": {"temperature": 0},
        }
    options: dict[str, Any] = {
        "model": config.model_id,
        "max_tokens": config.max_tokens,
        "output_config": {"effort": config.effort},
        "thinking": {"type": "adaptive"},
    }
    if config.provider == "anthropic":
        options["betas"] = [FALLBACK_BETA]
        options["fallbacks"] = "default"
    return options


def check_stop(response: Any) -> None:
    """Raise on a refusal; warn when the answer was cut off."""
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        raise RefusalError(
            getattr(details, "category", None), getattr(details, "explanation", None)
        )
    if response.stop_reason == "max_tokens":
        structlog.get_logger().warning("llm.truncated", model=response.model)


def usage_of(response: Any, *, purpose: str) -> Usage:
    """Token usage and cost of one call, logged as one structured line."""
    u = response.usage
    read = getattr(u, "cache_read_input_tokens", 0) or 0
    write = getattr(u, "cache_creation_input_tokens", 0) or 0
    price_in, price_out, price_read = PRICES.get(
        str(response.model).removeprefix("anthropic."), (0.0, 0.0, 0.0)
    )
    cost = (
        u.input_tokens * price_in
        + write * price_in * 1.25
        + read * price_read
        + u.output_tokens * price_out
    ) / 1e6
    usage = Usage(u.input_tokens, u.output_tokens, read, write, round(cost, 6))
    structlog.get_logger().info(
        "llm.call",
        purpose=purpose,
        model=response.model,
        stop_reason=response.stop_reason,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=read,
        cache_write_tokens=write,
        cost_usd=usage.cost_usd,
    )
    return usage


@dataclass(frozen=True, slots=True)
class Structured[T: BaseModel]:
    value: T | None
    error: str = ""
    usage: Usage | None = None


def strip_fence(text: str) -> str:
    """Small local models often wrap JSON in a Markdown fence despite the instructions."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        stripped = stripped.rsplit("```", 1)[0]
    return stripped.strip()


def local_structured[T: BaseModel](
    config: LlmConfig,
    *,
    system: str,
    prompt: str,
    output: type[T],
    purpose: str,
    transport: httpx2.BaseTransport | None = None,
) -> Structured[T]:
    """Structured output from a local model: constrained by the JSON schema where the server can (Ollama's
    ``format``), validated by us either way, retried once with the validation errors."""
    if not is_local_url(config.local_base_url):
        raise LocalProviderError(
            f"LLM_LOCAL_BASE_URL {config.local_base_url!r} is not a local address"
        )
    if transport is None and config.mode != "live":
        transport = _cassette(config)
    schema = output.model_json_schema()
    messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
    error = ""
    totals = [0, 0]
    with httpx2.Client(
        base_url=config.local_base_url.rstrip("/"),
        transport=transport,
        timeout=config.local_timeout_s,
    ) as http:
        for _attempt in range(2):
            text, used_in, used_out = _local_json_call(http, config, system, messages, schema)
            totals[0] += used_in
            totals[1] += used_out
            try:
                value = output.model_validate_json(strip_fence(text))
            except ValidationError as exc:
                error = f"invalid structured output: {exc.error_count()} errors"
                messages += [
                    {"role": "assistant", "content": text},
                    {
                        "role": "user",
                        "content": f"That answer is not valid ({exc.errors(include_url=False)[:3]}). "
                        "Answer again with only the JSON object.",
                    },
                ]
                continue
            return Structured(value, "", _local_usage(config, purpose, *totals))
    return Structured(None, error, _local_usage(config, purpose, *totals))


def _local_json_call(
    http: httpx2.Client,
    config: LlmConfig,
    system: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
) -> tuple[str, int, int]:
    if config.local_json == "ollama":
        body: dict[str, Any] = {
            "model": config.model_id,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "format": schema,  # Ollama constrains decoding to this schema
            "think": config.local_think,
            "keep_alive": config.local_keep_alive,
            "options": {"temperature": 0, "num_predict": config.local_max_tokens},
        }
        data = _post(http, "/api/chat", body)
        return (
            str((data.get("message") or {}).get("content", "")),
            int(data.get("prompt_eval_count") or 0),
            int(data.get("eval_count") or 0),
        )
    # Any Anthropic-compatible local server: the schema goes into the system prompt.
    instruction = (
        f"Answer with only a JSON object matching this JSON schema, no prose:\n{json.dumps(schema)}"
    )
    body = {
        "model": config.model_id,
        "max_tokens": config.local_max_tokens,
        "temperature": 0,
        "system": f"{system}\n\n{instruction}",
        "messages": messages,
    }
    data = _post(
        http,
        "/v1/messages",
        body,
        headers={"anthropic-version": "2023-06-01", "x-api-key": "local"},
    )
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    usage = data.get("usage") or {}
    return text, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


def _post(
    http: httpx2.Client, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
) -> dict[str, Any]:
    try:
        response = http.post(path, json=body, headers=headers)
    except httpx2.TransportError as exc:
        raise LocalProviderError(
            f"cannot reach the local model server ({type(exc).__name__}); is it running?"
        ) from exc
    if not response.is_success:
        raise LocalProviderError(
            f"the local model server answered {response.status_code}: {response.text[:300]}"
        )
    data: dict[str, Any] = response.json()
    return data


def _local_usage(config: LlmConfig, purpose: str, input_tokens: int, output_tokens: int) -> Usage:
    """Token counts from a local server are approximations; it costs nothing."""
    structlog.get_logger().info(
        "llm.call",
        purpose=purpose,
        model=config.model_id,
        provider="local",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=0.0,
    )
    return Usage(input_tokens, output_tokens, 0, 0, 0.0)
