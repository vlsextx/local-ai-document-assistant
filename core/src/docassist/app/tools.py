"""Tool registry: allowlist, citation ids and output limit (docs/specs/agent-loop.md, rules 3-4)."""

import json
from collections.abc import Sequence

from docassist.domain.agent import CitedSource, Passage, Tool, ToolError, ToolOutput
from docassist.domain.chat import ToolCall, ToolSpec

MAX_NAME_CHARS = 64
SEPARATOR = "\n\n"


class ToolRegistry:
    """Runs the tools it was given; one registry serves one agent turn (citation ids go on)."""

    def __init__(self, tools: Sequence[Tool], *, max_output_chars: int = 6000) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._max_output_chars = max_output_chars
        self._cited = 0

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(tool.spec for tool in self._tools.values())

    async def run(self, call: ToolCall) -> tuple[str, str | None, tuple[CitedSource, ...]]:
        """The content of the tool message, the error code or None, the new cited sources."""
        tool = self._tools.get(call.name)
        if tool is None:
            content = {
                "error": "unknown_tool",
                "detail": call.name[:MAX_NAME_CHARS],
                "allowed": list(self._tools),
            }
            return json.dumps(content), "unknown_tool", ()
        try:
            output = await tool.run(call.arguments)
        except ToolError as error:
            return json.dumps({"error": error.code, "detail": error.detail}), error.code, ()
        content, sources = self._render(output)
        return content, None, sources

    def _render(self, output: ToolOutput) -> tuple[str, tuple[CitedSource, ...]]:
        """Passages whole while they fit, then the text, cut to what is left (rule 4)."""
        pieces: list[str] = []
        sources: list[CitedSource] = []
        budget = self._max_output_chars
        for index, passage in enumerate(output.passages):
            cited_id = f"S{self._cited + 1}"
            rendered = _render_passage(cited_id, passage)
            cost = len(rendered) + (len(SEPARATOR) if pieces else 0)
            if cost > budget:
                pieces.append(f"[{len(output.passages) - index} more fragments not shown]")
                break
            self._cited += 1
            pieces.append(rendered)
            sources.append(CitedSource(cited_id, passage.source))
            budget -= cost
        if output.text:
            text = output.text
            room = max(budget - (len(SEPARATOR) if pieces else 0), 0)
            if len(text) > room:
                text = f"{text[:room]}\n[truncated: {len(text) - room} more characters]"
            pieces.append(text)
        return SEPARATOR.join(pieces) or "(no result)", tuple(sources)


def _render_passage(cited_id: str, passage: Passage) -> str:
    source = passage.source
    where = " > ".join((source.path, *source.heading_path))
    return f"[{cited_id}] {where} (lines {source.line_start}-{source.line_end})\n{passage.text}"
