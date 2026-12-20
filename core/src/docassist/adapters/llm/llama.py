"""Adapter of `ChatModelPort` to the OpenAI-compatible chat API of `llama-server` (ADR-0010)."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import httpx2

from docassist.domain.chat import (
    ChatEvent,
    ChatMessage,
    ContentDelta,
    Finished,
    FinishReason,
    ModelError,
    ModelErrorReason,
    ReasoningDelta,
    Refused,
    ToolCall,
    ToolCallRequested,
    ToolChoice,
    ToolSpec,
    Usage,
)

logger = logging.getLogger("docassist.llm")

PATH = "/v1/chat/completions"
CONNECT_TIMEOUT_SECONDS = 5.0
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (0.5, 1.0)  # waits before the second and the third attempt
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
FINISH_REASONS = {reason.value: reason for reason in FinishReason}


def create_client(url: str, *, api_key: str | None, read_timeout: float) -> httpx2.AsyncClient:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    timeout = httpx2.Timeout(read_timeout, connect=CONNECT_TIMEOUT_SECONDS)
    return httpx2.AsyncClient(base_url=url, headers=headers, timeout=timeout)


@dataclass
class _Metrics:
    attempts: int = 0
    usage: Usage | None = None
    outcome: str = "cancelled"  # the finish reason or the error reason, once known


@dataclass
class _PartialCall:
    id: str = ""
    name: str = ""
    arguments: str = ""


class LlamaChatModel:
    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        model: str,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._model = model
        self._sleep = sleep

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_tokens: int,
        response_schema: Mapping[str, object] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        body = _request_body(self._model, messages, tools, tool_choice, max_tokens, response_schema)
        metrics = _Metrics()
        started = time.monotonic()
        try:
            response = await self._send(body, metrics)
            try:
                async for event in _events(response, metrics):
                    yield event
            finally:
                await response.aclose()
        except ModelError as error:
            metrics.outcome = error.reason.value
            raise
        finally:
            _log(self._model, started, metrics)

    async def _send(self, body: Mapping[str, object], metrics: _Metrics) -> httpx2.Response:
        """Open the stream; retry only what fails before the first chunk (ADR-0010)."""
        status: int | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            metrics.attempts = attempt
            request = self._client.build_request("POST", PATH, json=body)
            try:
                response = await self._client.send(request, stream=True)
            except httpx2.ConnectError, httpx2.ConnectTimeout:
                status = None  # the server did not take the request: safe to retry
            except httpx2.TransportError as error:
                raise ModelError(ModelErrorReason.UNAVAILABLE) from error
            else:
                if response.is_success:
                    return response
                await response.aclose()
                status = response.status_code
                if status not in RETRY_STATUSES:
                    raise ModelError(ModelErrorReason.REJECTED, status=status)
            if attempt < MAX_ATTEMPTS:
                await self._sleep(BACKOFF_SECONDS[attempt - 1])
        raise ModelError(ModelErrorReason.UNAVAILABLE, status=status)


def _request_body(
    model: str,
    messages: Sequence[ChatMessage],
    tools: Sequence[ToolSpec],
    tool_choice: ToolChoice,
    max_tokens: int,
    response_schema: Mapping[str, object] | None,
) -> dict[str, object]:
    body: dict[str, object] = {
        "model": model,
        "messages": [_message(message) for message in messages],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
    }
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": dict(tool.parameters),
                },
            }
            for tool in tools
        ]
        body["tool_choice"] = tool_choice
    if response_schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "output", "strict": True, "schema": dict(response_schema)},
        }
    return body


def _message(message: ChatMessage) -> dict[str, object]:
    result: dict[str, object] = {"role": message.role.value, "content": message.content}
    if message.tool_calls:
        result["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in message.tool_calls
        ]
    if message.tool_call_id is not None:
        result["tool_call_id"] = message.tool_call_id
    return result


async def _events(response: httpx2.Response, metrics: _Metrics) -> AsyncIterator[ChatEvent]:
    """Turn the server-sent events of one response into port events."""
    calls: dict[int, _PartialCall] = {}
    finish: FinishReason | None = None
    received = False
    try:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line.removeprefix("data:").strip()
            if data == "[DONE]":
                break
            received = True
            chunk = _load(data)
            if (usage := _usage(chunk.get("usage"))) is not None:
                metrics.usage = usage
            for choice in _as_list(chunk.get("choices"))[:1]:
                choice = _as_dict(choice)
                delta = _as_dict(choice.get("delta"))
                for event in _text_events(delta):
                    yield event
                _collect_calls(delta, calls)
                if (reason := choice.get("finish_reason")) is not None:
                    finish = _finish_reason(reason)
    except httpx2.TransportError as error:
        reason = ModelErrorReason.INTERRUPTED if received else ModelErrorReason.UNAVAILABLE
        raise ModelError(reason) from error
    if finish is None:
        raise ModelError(ModelErrorReason.PROTOCOL)
    for index in sorted(calls):
        call = calls[index]
        if not call.id or not call.name:
            raise ModelError(ModelErrorReason.PROTOCOL)
        yield ToolCallRequested(ToolCall(call.id, call.name, call.arguments))
    metrics.outcome = finish.value
    yield Finished(finish, metrics.usage)


def _text_events(delta: Mapping[str, object]) -> list[ChatEvent]:
    events: list[ChatEvent] = []
    if isinstance(text := delta.get("reasoning_content"), str) and text:
        events.append(ReasoningDelta(text))
    if isinstance(text := delta.get("content"), str) and text:
        events.append(ContentDelta(text))
    if isinstance(text := delta.get("refusal"), str) and text:
        events.append(Refused(text))
    return events


def _collect_calls(delta: Mapping[str, object], calls: dict[int, _PartialCall]) -> None:
    for part in _as_list(delta.get("tool_calls")):
        part = _as_dict(part)
        index = part.get("index")
        if not isinstance(index, int):
            raise ModelError(ModelErrorReason.PROTOCOL)
        call = calls.setdefault(index, _PartialCall())
        if isinstance(call_id := part.get("id"), str) and call_id:
            call.id = call_id
        function = _as_dict(part.get("function"))
        if isinstance(name := function.get("name"), str) and name:
            call.name = name
        if isinstance(arguments := function.get("arguments"), str):
            call.arguments += arguments


def _finish_reason(value: object) -> FinishReason:
    if isinstance(value, str) and value in FINISH_REASONS:
        return FINISH_REASONS[value]
    raise ModelError(ModelErrorReason.PROTOCOL)


def _usage(value: object) -> Usage | None:
    if value is None:
        return None
    usage = _as_dict(value)
    prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if not isinstance(prompt, int) or not isinstance(completion, int):
        raise ModelError(ModelErrorReason.PROTOCOL)
    return Usage(prompt, completion)


def _load(data: str) -> dict[str, object]:
    try:
        return _as_dict(json.loads(data))
    except json.JSONDecodeError as error:
        raise ModelError(ModelErrorReason.PROTOCOL) from error


def _as_dict(value: object) -> dict[str, object]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ModelError(ModelErrorReason.PROTOCOL)
    return cast(dict[str, object], value)


def _as_list(value: object) -> list[object]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ModelError(ModelErrorReason.PROTOCOL)
    return cast(list[object], value)


def _log(model: str, started: float, metrics: _Metrics) -> None:
    usage = metrics.usage
    logger.info(
        "chat request model=%s latency_ms=%d input_tokens=%s output_tokens=%s"
        " finish=%s attempts=%d",
        model,
        round((time.monotonic() - started) * 1000),
        usage.input_tokens if usage else "-",
        usage.output_tokens if usage else "-",
        metrics.outcome,
        metrics.attempts,
    )
