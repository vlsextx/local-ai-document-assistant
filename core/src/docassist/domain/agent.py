"""Agent loop: tools and their results (docs/specs/agent-loop.md)."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from docassist.domain.chat import (
    ContentDelta,
    ReasoningDelta,
    Refused,
    ToolCall,
    ToolSpec,
    Usage,
)


@dataclass(frozen=True)
class SourceRef:
    """Where a fragment comes from (FR-10)."""

    path: str  # relative to the location, with `/`
    heading_path: tuple[str, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class Passage:
    source: SourceRef
    text: str


@dataclass(frozen=True)
class ToolOutput:
    text: str = ""  # plain result, for example a list of files
    passages: tuple[Passage, ...] = ()  # document fragments; the registry gives them citation ids


class ToolError(Exception):
    """An expected failure of a tool that the model and the user see."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code  # "invalid_arguments", "access_denied", "not_found", "parse_failed"
        self.detail = detail  # short, without file content


class Tool(Protocol):
    @property
    def spec(self) -> ToolSpec: ...

    async def run(self, arguments: str) -> ToolOutput:
        """Run with the JSON arguments the model wrote; expected failures raise `ToolError`."""
        ...


@dataclass(frozen=True)
class CitedSource:
    id: str  # "S1", "S2", ... in the order the fragments were returned
    source: SourceRef


@dataclass(frozen=True)
class ToolStarted:
    call: ToolCall


@dataclass(frozen=True)
class ToolFinished:
    call_id: str
    name: str
    content: str  # exactly what the model gets as the tool message
    error: str | None  # the error code, or None


class AgentFinishReason(StrEnum):
    ANSWERED = "answered"
    TOO_LONG = "too_long"  # a request reached max_tokens (FR-17)
    STEP_LIMIT = "step_limit"  # the model still called tools on the last step
    REFUSED = "refused"


@dataclass(frozen=True)
class AgentFinished:
    reason: AgentFinishReason
    sources: tuple[CitedSource, ...]
    usage: Usage  # summed over the requests of the turn


type AgentEvent = (
    ReasoningDelta | ContentDelta | Refused | ToolStarted | ToolFinished | AgentFinished
)
