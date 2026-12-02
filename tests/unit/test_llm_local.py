"""The local provider (D-90): the capability table, the URL guard, request options, and structured output with our
own check. No model server is needed: ``httpx2.MockTransport`` plays it."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from prj_ai_doc_extract.llm.client import (
    LlmConfig,
    LocalProviderError,
    capabilities,
    is_local_url,
    local_structured,
    make_client,
    request_options,
    strip_fence,
)

LOCAL = LlmConfig(provider="local", mode="live")


class Pick(BaseModel):
    tags: list[str]


def server(replies: list[dict[str, Any]], seen: list[httpx2.Request]) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=replies[min(len(seen), len(replies)) - 1])

    return httpx2.MockTransport(handle)


def ollama(content: str) -> dict[str, Any]:
    return {
        "message": {"role": "assistant", "content": content},
        "prompt_eval_count": 40,
        "eval_count": 9,
    }


def vars_of(caps: object) -> list[bool]:
    return [bool(getattr(caps, name)) for name in caps.__slots__]  # type: ignore[attr-defined]


def body(request: httpx2.Request) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(request.content)
    return data


def test_a_local_server_has_none_of_the_extras() -> None:
    local = capabilities(LOCAL)
    assert not any(vars_of(local))
    assert all(vars_of(capabilities(LlmConfig())))
    assert not capabilities(LlmConfig(provider="bedrock")).refusal_fallback


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://127.0.0.1:11434", True),
        ("http://localhost:1234", True),
        ("http://host.docker.internal:11434", True),
        ("http://192.168.1.20:11434", True),
        ("http://[::1]:8080", True),
        ("https://api.anthropic.com", False),
        ("http://ollama.example.com:11434", False),
        ("not a url", False),
    ],
)
def test_local_is_derived_from_the_host(url: str, local: bool) -> None:
    assert is_local_url(url) is local


def test_a_remote_url_is_refused() -> None:
    remote = LlmConfig(provider="local", mode="live", local_base_url="https://models.example.com")
    with pytest.raises(LocalProviderError, match="not a local address"):
        make_client(remote)
    with pytest.raises(LocalProviderError, match="not a local address"):
        local_structured(remote, system="s", prompt="p", output=Pick, purpose="test")


def test_the_client_points_at_the_local_server() -> None:
    client = make_client(LOCAL)
    assert str(client.base_url).startswith("http://127.0.0.1:11434")
    assert client.max_retries == 0
    assert LOCAL.model_id == "qwen3:8b"


def test_request_options_send_nothing_a_local_server_lacks() -> None:
    assert request_options(LOCAL) == {
        "model": "qwen3:8b",
        "max_tokens": 2048,
        "thinking": {"type": "disabled"},
        "extra_body": {"temperature": 0},
    }
    thinking = request_options(LlmConfig(provider="local", local_think=True))["thinking"]
    assert thinking == {"type": "enabled", "budget_tokens": 1024}


def test_structured_output_uses_ollamas_schema_format() -> None:
    seen: list[httpx2.Request] = []
    answer = local_structured(
        LOCAL,
        system="Pick tags.",
        prompt="text",
        output=Pick,
        purpose="test",
        transport=server([ollama('{"tags": ["billing"]}')], seen),
    )
    assert answer.value == Pick(tags=["billing"])
    assert answer.usage is not None
    assert (answer.usage.input_tokens, answer.usage.output_tokens, answer.usage.cost_usd) == (
        40,
        9,
        0.0,
    )
    sent = body(seen[0])
    assert seen[0].url.path == "/api/chat"
    assert sent["format"] == Pick.model_json_schema()
    assert sent["think"] is False
    assert sent["stream"] is False
    assert sent["messages"][0] == {"role": "system", "content": "Pick tags."}


def test_a_fenced_answer_is_accepted() -> None:
    assert strip_fence('```json\n{"tags": []}\n```') == '{"tags": []}'
    answer = local_structured(
        LOCAL,
        system="s",
        prompt="p",
        output=Pick,
        purpose="test",
        transport=server([ollama('```json\n{"tags": ["a"]}\n```')], []),
    )
    assert answer.value == Pick(tags=["a"])


def test_an_invalid_answer_is_retried_once_with_the_errors() -> None:
    seen: list[httpx2.Request] = []
    answer = local_structured(
        LOCAL,
        system="s",
        prompt="p",
        output=Pick,
        purpose="test",
        transport=server([ollama("not json"), ollama('{"tags": ["b"]}')], seen),
    )
    assert answer.value == Pick(tags=["b"])
    assert len(seen) == 2
    retry = body(seen[1])["messages"]
    assert [m["role"] for m in retry] == ["system", "user", "assistant", "user"]
    assert "not valid" in retry[-1]["content"]


def test_two_invalid_answers_are_an_error_not_an_exception() -> None:
    seen: list[httpx2.Request] = []
    answer = local_structured(
        LOCAL,
        system="s",
        prompt="p",
        output=Pick,
        purpose="test",
        transport=server([ollama("{}")], seen),
    )
    assert answer.value is None
    assert answer.error.startswith("invalid structured output")
    assert len(seen) == 2


def test_prompt_mode_puts_the_schema_in_the_system_prompt() -> None:
    seen: list[httpx2.Request] = []
    reply = {
        "content": [{"type": "text", "text": '{"tags": ["c"]}'}],
        "usage": {"input_tokens": 5, "output_tokens": 3},
    }
    config = LlmConfig(provider="local", mode="live", local_json="prompt")
    answer = local_structured(
        config, system="s", prompt="p", output=Pick, purpose="test", transport=server([reply], seen)
    )
    assert answer.value == Pick(tags=["c"])
    assert seen[0].url.path == "/v1/messages"
    assert "JSON schema" in body(seen[0])["system"]


def failing(
    exc: Callable[[httpx2.Request], Exception] | None, status: int = 500
) -> httpx2.MockTransport:
    def handle(request: httpx2.Request) -> httpx2.Response:
        if exc is not None:
            raise exc(request)
        return httpx2.Response(status, text="model not found")

    return httpx2.MockTransport(handle)


def test_server_problems_are_clear_errors() -> None:
    def refused(request: httpx2.Request) -> Exception:
        return httpx2.ConnectError("refused", request=request)

    with pytest.raises(LocalProviderError, match="is it running"):
        local_structured(
            LOCAL, system="s", prompt="p", output=Pick, purpose="test", transport=failing(refused)
        )
    with pytest.raises(LocalProviderError, match="answered 404"):
        local_structured(
            LOCAL, system="s", prompt="p", output=Pick, purpose="test", transport=failing(None, 404)
        )
