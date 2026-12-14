"""Port to the chat model (ADR-0009); the `llama-server` adapter implements it (ADR-0008)."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text as the model wrote it; the tool validates it


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str
    tool_calls: tuple[ToolCall, ...] = ()  # assistant messages that called tools
    tool_call_id: str | None = None  # tool messages: the call they answer


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: Mapping[str, object]  # JSON Schema of the arguments


@dataclass(frozen=True)
class ReasoningDelta:
    text: str


@dataclass(frozen=True)
class ContentDelta:
    text: str


@dataclass(frozen=True)
class ToolCallRequested:
    call: ToolCall


class FinishReason(StrEnum):
    STOP = "stop"
    TOOL_CALLS = "tool_calls"
    LENGTH = "length"  # max_tokens reached: the "too long" event (FR-17)


@dataclass(frozen=True)
class Finished:
    reason: FinishReason


type ChatEvent = ReasoningDelta | ContentDelta | ToolCallRequested | Finished

# "none" forces a final answer without tools (last agent step, ADR-0008).
type ToolChoice = Literal["auto", "none"]


class ChatModelPort(Protocol):
    def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_tokens: int,
    ) -> AsyncIterator[ChatEvent]:
        """Stream one model turn; the last event is `Finished`."""
        ...
