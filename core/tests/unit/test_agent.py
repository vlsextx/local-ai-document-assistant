"""Agent loop against the fake model and fake tools (docs/specs/agent-loop.md, rules 5-8)."""

import pytest
from fakes import FakeChatModel, FakeTool

from docassist.app.agent import run_agent
from docassist.app.tools import ToolRegistry
from docassist.domain.agent import (
    AgentEvent,
    AgentFinished,
    AgentFinishReason,
    CitedSource,
    Passage,
    SourceRef,
    ToolFinished,
    ToolOutput,
    ToolStarted,
)
from docassist.domain.chat import (
    ChatEvent,
    ChatMessage,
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

QUESTION = "How long is the warranty?"
SOURCE = SourceRef("guide.md", ("Pump", "Warranty"), 7, 7)
READ_CALL = ToolCall("c1", "read_document", '{"path": "guide.md"}')
NO_USAGE = Usage(0, 0)


@pytest.fixture
def read() -> FakeTool:
    return FakeTool("read_document", ToolOutput(passages=(Passage(SOURCE, "24 months."),)))


def tool_step(*calls: ToolCall, usage: Usage | None = None) -> tuple[ChatEvent, ...]:
    requested = tuple(ToolCallRequested(call) for call in calls)
    return (ReasoningDelta("look it up"), *requested, Finished(FinishReason.TOOL_CALLS, usage))


def answer(text: str = "24 months [S1].", usage: Usage | None = None) -> tuple[ChatEvent, ...]:
    return (ContentDelta(text), Finished(FinishReason.STOP, usage))


async def run(model: FakeChatModel, *tools: FakeTool, max_steps: int = 8) -> list[AgentEvent]:
    registry = ToolRegistry(tools)
    return [event async for event in run_agent(model, registry, QUESTION, max_steps=max_steps)]


def finished(events: list[AgentEvent]) -> AgentFinished:
    last = events[-1]
    assert isinstance(last, AgentFinished)
    return last


# Answers


async def test_answers_without_tools_in_one_request(read: FakeTool) -> None:
    model = FakeChatModel(answer("4"))

    events = await run(model, read)

    assert events == [ContentDelta("4"), AgentFinished(AgentFinishReason.ANSWERED, (), NO_USAGE)]
    [request] = model.requests
    assert request.tool_choice == "auto"
    assert request.tools == (read.spec,)
    assert request.max_tokens == 8192
    system, user = request.messages
    assert system.role is Role.SYSTEM
    assert "[S" in system.content  # tells the model how to cite
    assert user == ChatMessage(Role.USER, QUESTION)


async def test_runs_a_tool_call_and_answers_with_the_sources(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(READ_CALL), answer())

    events = await run(model, read)

    tool_content = "[S1] guide.md > Pump > Warranty (lines 7-7)\n24 months."
    assert events == [
        ReasoningDelta("look it up"),
        ToolStarted(READ_CALL),
        ToolFinished("c1", "read_document", tool_content, None),
        ContentDelta("24 months [S1]."),
        AgentFinished(AgentFinishReason.ANSWERED, (CitedSource("S1", SOURCE),), NO_USAGE),
    ]
    *_, assistant, tool = model.requests[1].messages
    assert assistant == ChatMessage(Role.ASSISTANT, "", tool_calls=(READ_CALL,))
    assert tool == ChatMessage(Role.TOOL, tool_content, tool_call_id="c1")


async def test_runs_several_calls_of_one_step_in_order(read: FakeTool) -> None:
    second = ToolCall("c2", "read_document", '{"path": "other.md"}')
    model = FakeChatModel(tool_step(READ_CALL, second), answer())

    events = await run(model, read)

    started = [e.call.id for e in events if isinstance(e, ToolStarted)]
    assert started == ["c1", "c2"]
    assert [s.id for s in finished(events).sources] == ["S1", "S2"]
    assert [m.tool_call_id for m in model.requests[1].messages[-2:]] == ["c1", "c2"]


async def test_an_unknown_tool_goes_back_to_the_model_and_the_turn_goes_on(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(ToolCall("c1", "delete_everything", "{}")), answer("no"))

    events = await run(model, read)

    [tool_result] = [e for e in events if isinstance(e, ToolFinished)]
    assert tool_result.error == "unknown_tool"
    assert finished(events).reason is AgentFinishReason.ANSWERED
    assert len(model.requests) == 2
    assert model.requests[1].messages[-1].content == tool_result.content


# Limits


async def test_the_last_step_has_no_tools_and_ends_the_turn(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(READ_CALL), tool_step(READ_CALL), tool_step(READ_CALL))

    events = await run(model, read, max_steps=3)

    assert [r.tool_choice for r in model.requests] == ["auto", "auto", "none"]
    assert finished(events).reason is AgentFinishReason.STEP_LIMIT
    assert len(read.arguments) == 2  # the call of the last step did not run


async def test_the_default_step_limit_is_eight() -> None:
    tool = FakeTool("read_document", ToolOutput("text"))
    model = FakeChatModel(*(tool_step(READ_CALL) for _ in range(8)))

    events = [event async for event in run_agent(model, ToolRegistry([tool]), QUESTION)]

    assert len(model.requests) == 8
    assert model.requests[-1].tool_choice == "none"
    assert finished(events).reason is AgentFinishReason.STEP_LIMIT


async def test_an_answer_on_the_last_step_is_answered(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(READ_CALL), answer())

    events = await run(model, read, max_steps=2)

    assert finished(events).reason is AgentFinishReason.ANSWERED


async def test_the_generation_limit_ends_the_turn_as_too_long(read: FakeTool) -> None:
    model = FakeChatModel((ContentDelta("24 mon"), Finished(FinishReason.LENGTH)))

    events = await run(model, read)

    assert finished(events).reason is AgentFinishReason.TOO_LONG
    assert len(model.requests) == 1


async def test_a_refusal_ends_the_turn(read: FakeTool) -> None:
    model = FakeChatModel((Refused("no"), Finished(FinishReason.STOP)))

    events = await run(model, read)

    assert events[0] == Refused("no")
    assert finished(events).reason is AgentFinishReason.REFUSED


async def test_sums_the_usage_of_the_requests(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(READ_CALL, usage=Usage(100, 20)), answer(usage=Usage(150, 30)))

    events = await run(model, read)

    assert finished(events).usage == Usage(250, 50)


async def test_missing_usage_counts_as_zero(read: FakeTool) -> None:
    model = FakeChatModel(tool_step(READ_CALL), answer(usage=Usage(150, 30)))

    events = await run(model, read)

    assert finished(events).usage == Usage(150, 30)


async def test_a_model_error_propagates(read: FakeTool) -> None:
    model = FakeChatModel((ContentDelta("24"), ModelError(ModelErrorReason.INTERRUPTED)))

    with pytest.raises(ModelError):
        await run(model, read)


async def test_a_stream_without_an_end_is_a_protocol_error(read: FakeTool) -> None:
    model = FakeChatModel((ContentDelta("24"),))

    with pytest.raises(ModelError) as excinfo:
        await run(model, read)

    assert excinfo.value.reason is ModelErrorReason.PROTOCOL
