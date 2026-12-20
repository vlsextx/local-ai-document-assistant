"""Agent loop: tools and their results (docs/specs/agent-loop.md)."""

from dataclasses import dataclass
from typing import Protocol

from docassist.domain.chat import ToolSpec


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
