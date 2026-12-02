"""Record and replay the model's HTTP traffic (an ``httpx2`` transport under the real SDK client; the SDK is built on httpx2).

A cassette is a JSON list of responses served **in order** (and again from the start when it runs out, so a
recorded-mode service can answer repeatedly); requests are checked only for method and path, so a prompt edit
does not break every test. Record with ``LLM_MODE=record`` (needs a key, spends tokens), commit the
cassette, and ``ci`` replays it. Secrets never reach a cassette: only response status, a few headers and the body
are stored.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2

KEPT_HEADERS = ("content-type", "request-id")


class CassetteError(RuntimeError):
    pass


class CassetteTransport(httpx2.BaseTransport):
    def __init__(
        self, path: Path, *, record: bool = False, real: httpx2.BaseTransport | None = None
    ) -> None:
        self.path = path
        self.record = record
        self._real = real or (httpx2.HTTPTransport() if record else None)
        self._interactions: list[dict[str, Any]] = [] if record else self._load()
        self._next = 0

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            raise CassetteError(f"no cassette at {self.path} (record one with LLM_MODE=record)")
        data: list[dict[str, Any]] = json.loads(self.path.read_text(encoding="utf-8"))
        return data

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        if self.record:
            if self._real is None:  # pragma: no cover - set in __init__ when recording
                raise CassetteError("recording needs a real transport")
            response = self._real.handle_request(request)
            body = response.read()
            self._interactions.append(
                {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "headers": {
                        k: v for k, v in response.headers.items() if k.lower() in KEPT_HEADERS
                    },
                    "body": body.decode("utf-8"),
                }
            )
            self.save()
            return httpx2.Response(
                response.status_code, headers=response.headers, content=body, request=request
            )
        if not self._interactions:
            raise CassetteError(f"{self.path.name}: the cassette is empty")
        recorded = self._interactions[self._next % len(self._interactions)]
        self._next += 1
        if recorded["method"] != request.method or recorded["path"] != request.url.path:
            raise CassetteError(
                f"{self.path.name}: expected {recorded['method']} {recorded['path']}, got {request.method} {request.url.path}"
            )
        return httpx2.Response(
            recorded["status"],
            headers=recorded["headers"],
            content=recorded["body"].encode(),
            request=request,
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._interactions, indent=2) + "\n", encoding="utf-8")


def message_json(
    text_blocks: list[dict[str, Any]],
    *,
    model: str = "claude-opus-5-5",
    stop_reason: str = "end_turn",
) -> str:
    """A Messages API response body, for hand-written cassettes in tests."""
    return json.dumps(
        {
            "id": "msg_recorded",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": text_blocks,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 1200,
                "output_tokens": 80,
                "cache_read_input_tokens": 1000,
                "cache_creation_input_tokens": 0,
            },
        }
    )


def sse_body(text: str, *, model: str = "claude-opus-5-5") -> str:
    """A streamed Messages API response (server-sent events) with one text block, for hand-written cassettes."""
    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_recorded",
                    "type": "message",
                    "role": "assistant",
                    "model": model,
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 1200, "output_tokens": 1},
                },
            },
        ),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
    ]
    for word in text.split(" "):
        events.append(
            (
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": word + " "},
                },
            )
        )
    events += [
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        (
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 40},
            },
        ),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
