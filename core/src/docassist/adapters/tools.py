"""Read-only agent tools on one document location (docs/specs/agent-loop.md, Tools)."""

from docassist.adapters.files import FileSandbox
from docassist.domain.agent import ToolOutput
from docassist.domain.chat import ToolSpec


class ListDocumentsTool:
    def __init__(self, sandbox: FileSandbox) -> None:
        self._sandbox = sandbox

    @property
    def spec(self) -> ToolSpec:
        raise NotImplementedError

    async def run(self, arguments: str) -> ToolOutput:
        raise NotImplementedError


class ReadDocumentTool:
    def __init__(self, sandbox: FileSandbox) -> None:
        self._sandbox = sandbox

    @property
    def spec(self) -> ToolSpec:
        raise NotImplementedError

    async def run(self, arguments: str) -> ToolOutput:
        raise NotImplementedError
