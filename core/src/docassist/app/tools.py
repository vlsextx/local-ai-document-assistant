"""Tool registry: allowlist, citation ids and output limit (docs/specs/agent-loop.md, rules 3-4)."""

from collections.abc import Sequence

from docassist.domain.agent import CitedSource, Tool
from docassist.domain.chat import ToolCall, ToolSpec


class ToolRegistry:
    """Runs the tools it was given; one registry serves one agent turn (citation ids go on)."""

    def __init__(self, tools: Sequence[Tool], *, max_output_chars: int = 6000) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._max_output_chars = max_output_chars

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        raise NotImplementedError

    async def run(self, call: ToolCall) -> tuple[str, str | None, tuple[CitedSource, ...]]:
        """The content of the tool message, the error code or None, the new cited sources."""
        raise NotImplementedError
