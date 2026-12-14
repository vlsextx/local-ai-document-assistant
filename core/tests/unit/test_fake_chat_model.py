"""The fake chat model replays scripted turns through `ChatModelPort` (ADR-0009)."""

from collections.abc import Sequence

import pytest
from fakes import ChatRequest, FakeChatModel

from docassist.domain.chat import (
    ChatEvent,
    ChatMessage,
    ChatModelPort,
    ContentDelta,
    Finished,
    FinishReason,
    ReasoningDelta,
    Role,
    ToolCall,
    ToolCallRequested,
    ToolChoice,
    ToolSpec,
)

QUESTION = (ChatMessage(Role.USER, "What is the torque?"),)
SEARCH = ToolSpec("search", "Search the documents", {"type": "object"})


async def collect(
    model: ChatModelPort, *, tools: Sequence[ToolSpec] = (), tool_choice: ToolChoice = "auto"
) -> list[ChatEvent]:
    stream = model.stream(QUESTION, tools=tools, tool_choice=tool_choice, max_tokens=100)
    return [event async for event in stream]


async def test_replays_one_scripted_turn_per_call() -> None:
    call = ToolCall("c1", "search", '{"query": "torque"}')
    first = (
        ReasoningDelta("look it up"),
        ToolCallRequested(call),
        Finished(FinishReason.TOOL_CALLS),
    )
    second = (ContentDelta("12 Nm [S1]"), Finished(FinishReason.STOP))
    model = FakeChatModel(first, second)

    assert await collect(model) == list(first)
    assert await collect(model) == list(second)


async def test_records_each_request() -> None:
    model = FakeChatModel((Finished(FinishReason.STOP),))

    await collect(model, tools=(SEARCH,), tool_choice="none")

    assert model.requests == [ChatRequest(QUESTION, (SEARCH,), "none", 100)]


async def test_fails_when_no_scripted_turn_is_left() -> None:
    model = FakeChatModel()

    with pytest.raises(AssertionError, match="no scripted turn left"):
        await collect(model)
