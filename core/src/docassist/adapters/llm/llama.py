"""Adapter of `ChatModelPort` to the OpenAI-compatible chat API of `llama-server` (ADR-0010)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence

import httpx2

from docassist.domain.chat import ChatEvent, ChatMessage, ToolChoice, ToolSpec


def create_client(url: str, *, api_key: str | None, read_timeout: float) -> httpx2.AsyncClient:
    raise NotImplementedError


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
        raise NotImplementedError
        yield  # makes this an async generator
