"""Test doubles for the domain ports (ADR-0009)."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass

from docassist.domain.chat import ChatEvent, ChatMessage, ModelError, ToolChoice, ToolSpec


@dataclass(frozen=True)
class ChatRequest:
    messages: tuple[ChatMessage, ...]
    tools: tuple[ToolSpec, ...]
    tool_choice: ToolChoice
    max_tokens: int
    response_schema: Mapping[str, object] | None = None


class FakeChatModel:
    """`ChatModelPort` that replays one scripted turn per `stream` call and records the requests.

    A `ModelError` in a turn is raised when the replay reaches it.
    """

    def __init__(self, *turns: Sequence[ChatEvent | ModelError]) -> None:
        self._turns = [tuple(turn) for turn in turns]
        self.requests: list[ChatRequest] = []

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_tokens: int,
        response_schema: Mapping[str, object] | None = None,
    ) -> AsyncIterator[ChatEvent]:
        self.requests.append(
            ChatRequest(tuple(messages), tuple(tools), tool_choice, max_tokens, response_schema)
        )
        if not self._turns:
            raise AssertionError(f"no scripted turn left for request {len(self.requests)}")
        for event in self._turns.pop(0):
            if isinstance(event, ModelError):
                raise event
            yield event
