"""Agent loop: model steps with read-only tools and a step limit (docs/specs/agent-loop.md)."""

from collections.abc import AsyncIterator

from docassist.app.tools import ToolRegistry
from docassist.domain.agent import AgentEvent
from docassist.domain.chat import ChatModelPort


async def run_agent(
    model: ChatModelPort,
    registry: ToolRegistry,
    question: str,
    *,
    max_steps: int = 8,
    max_tokens: int = 8192,
) -> AsyncIterator[AgentEvent]:
    raise NotImplementedError
    yield  # makes this an async generator
