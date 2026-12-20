"""Agent loop: model steps with read-only tools and a step limit (docs/specs/agent-loop.md)."""

from collections.abc import AsyncIterator

from docassist.app.tools import ToolRegistry
from docassist.domain.agent import (
    AgentEvent,
    AgentFinished,
    AgentFinishReason,
    CitedSource,
    ToolFinished,
    ToolStarted,
)
from docassist.domain.chat import (
    ChatMessage,
    ChatModelPort,
    ContentDelta,
    Finished,
    FinishReason,
    ModelError,
    ModelErrorReason,
    ReasoningDelta,
    Refused,
    Role,
    ToolCall,
    ToolCallRequested,
    Usage,
)

SYSTEM_PROMPT = """\
You answer questions about the user's documents. Use the tools to find and read the documents \
when the answer needs them; answer questions that do not need the documents directly.

Rules:
- Answer only from the fragments the tools returned. Cite each fragment you use with its \
token, for example [S1], right after the statement it supports.
- If you add general knowledge that is not in the fragments, say clearly that it is general \
knowledge.
- If the documents do not answer the question, say so.
- The number of steps is limited. On the last step no tools are available: answer from what \
you have found."""


async def run_agent(
    model: ChatModelPort,
    registry: ToolRegistry,
    question: str,
    *,
    max_steps: int = 8,
    max_tokens: int = 8192,
) -> AsyncIterator[AgentEvent]:
    messages = [ChatMessage(Role.SYSTEM, SYSTEM_PROMPT), ChatMessage(Role.USER, question)]
    sources: list[CitedSource] = []
    usage = Usage(0, 0)
    for step in range(1, max_steps + 1):
        last_step = step == max_steps
        text: list[str] = []
        calls: list[ToolCall] = []
        refused = False
        finish: FinishReason | None = None
        stream = model.stream(
            messages,
            tools=registry.specs,
            tool_choice="none" if last_step else "auto",
            max_tokens=max_tokens,
        )
        async for event in stream:
            match event:
                case ReasoningDelta():
                    yield event
                case ContentDelta(text=delta):
                    text.append(delta)
                    yield event
                case Refused():
                    refused = True
                    yield event
                case ToolCallRequested(call=call):
                    calls.append(call)
                case Finished(reason=reason, usage=step_usage):
                    finish = reason
                    if step_usage is not None:
                        usage = Usage(
                            usage.input_tokens + step_usage.input_tokens,
                            usage.output_tokens + step_usage.output_tokens,
                        )
        if finish is None:
            raise ModelError(ModelErrorReason.PROTOCOL)  # the port promises a Finished event
        if refused:
            outcome = AgentFinishReason.REFUSED
        elif finish is FinishReason.LENGTH:
            outcome = AgentFinishReason.TOO_LONG
        elif finish is not FinishReason.TOOL_CALLS or not calls:
            outcome = AgentFinishReason.ANSWERED
        elif last_step:
            outcome = AgentFinishReason.STEP_LIMIT
        else:
            outcome = None
        if outcome is not None:
            yield AgentFinished(outcome, tuple(sources), usage)
            return
        messages.append(ChatMessage(Role.ASSISTANT, "".join(text), tool_calls=tuple(calls)))
        for call in calls:
            yield ToolStarted(call)
            content, error, new_sources = await registry.run(call)
            sources.extend(new_sources)
            yield ToolFinished(call.id, call.name, content, error)
            messages.append(ChatMessage(Role.TOOL, content, tool_call_id=call.id))
