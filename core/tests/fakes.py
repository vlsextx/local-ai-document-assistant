"""Test doubles for the domain ports (ADR-0009)."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass

from docassist.domain.agent import ToolOutput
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


class FakeTool:
    """Returns a fixed output, or raises a fixed error, and records its arguments."""

    def __init__(self, name: str, result: ToolOutput | Exception) -> None:
        self._name = name
        self._result = result
        self.arguments: list[str] = []

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(self._name, f"the {self._name} tool", {"type": "object"})

    async def run(self, arguments: str) -> ToolOutput:
        self.arguments.append(arguments)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result
