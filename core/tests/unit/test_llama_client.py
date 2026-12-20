"""The llama-server adapter of the chat-model port (docs/specs/llama-client.md)."""

import json
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any

import httpx2
import pytest

from docassist.adapters.llm import LlamaChatModel, create_client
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
    ToolChoice,
    ToolSpec,
    Usage,
)

BASE_URL = "http://127.0.0.1:9931"
MODEL = "test-model"
FAKE_KEY = "sk-fake-0123456789abcdef"
PRIVATE_TEXT = "the private plan"  # message text that must not be logged
QUESTION = (ChatMessage(Role.USER, PRIVATE_TEXT),)
LIST_TOOL = ToolSpec("list_documents", "List files", {"type": "object"})

type Reply = httpx2.Response | Exception


# Server-sent events


def chunk(delta: dict[str, object] | None = None, finish: str | None = None) -> dict[str, object]:
    return {"choices": [{"index": 0, "delta": delta or {}, "finish_reason": finish}]}


def usage_chunk(prompt: int, completion: int) -> dict[str, object]:
    return {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


def sse(*chunks: dict[str, object], done: bool = True) -> bytes:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()


def ok(*chunks: dict[str, object], done: bool = True) -> httpx2.Response:
    return httpx2.Response(200, content=sse(*chunks, done=done))


ANSWER = (
    chunk({"role": "assistant"}),
    chunk({"reasoning_content": "think"}),
    chunk({"content": "12 Nm"}),
    chunk(finish="stop"),
    usage_chunk(12, 5),
)


class BrokenStream(httpx2.AsyncByteStream):
    """Sends its data, then the connection fails."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._data
        raise httpx2.ReadError("connection reset")


# Test double of the server


class Server:
    """Answers each request with the next scripted reply and records the requests."""

    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def body(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


class Sleeps:
    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)


def adapter(
    server: Server, sleeps: Sleeps | None = None, headers: dict[str, str] | None = None
) -> LlamaChatModel:
    client = httpx2.AsyncClient(
        base_url=BASE_URL, transport=httpx2.MockTransport(server.handle), headers=headers
    )
    return LlamaChatModel(client, model=MODEL, sleep=sleeps or Sleeps())


async def collect(
    model: LlamaChatModel,
    *,
    tools: tuple[ToolSpec, ...] = (),
    tool_choice: ToolChoice = "auto",
    response_schema: Mapping[str, object] | None = None,
) -> list[ChatEvent]:
    stream = model.stream(
        QUESTION,
        tools=tools,
        tool_choice=tool_choice,
        max_tokens=100,
        response_schema=response_schema,
    )
    return [event async for event in stream]


# Request


async def test_sends_a_plain_streaming_request() -> None:
    server = Server(ok(*ANSWER))

    await collect(adapter(server))

    request = server.requests[0]
    assert request.method == "POST"
    assert request.url.path == "/v1/chat/completions"
    assert server.body() == {
        "model": MODEL,
        "messages": [{"role": "user", "content": PRIVATE_TEXT}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 100,
    }


async def test_sends_tools_and_the_tool_choice() -> None:
    server = Server(ok(*ANSWER))

    await collect(adapter(server), tools=(LIST_TOOL,), tool_choice="none")

    body = server.body()
    assert body["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "list_documents",
                "description": "List files",
                "parameters": {"type": "object"},
            },
        }
    ]
    assert body["tool_choice"] == "none"


async def test_sends_the_response_schema() -> None:
    schema = {"type": "object", "properties": {"verdict": {"type": "string"}}}
    server = Server(ok(*ANSWER))

    await collect(adapter(server), response_schema=schema)

    assert server.body()["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "output", "strict": True, "schema": schema},
    }


async def test_sends_assistant_tool_calls_and_tool_results() -> None:
    call = ToolCall("c1", "list_documents", '{"folder": ""}')
    messages = (
        *QUESTION,
        ChatMessage(Role.ASSISTANT, "", tool_calls=(call,)),
        ChatMessage(Role.TOOL, "a.md", tool_call_id="c1"),
    )
    server = Server(ok(*ANSWER))

    _ = [event async for event in adapter(server).stream(messages, max_tokens=100)]

    assert server.body()["messages"][1:] == [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "list_documents", "arguments": '{"folder": ""}'},
                }
            ],
        },
        {"role": "tool", "content": "a.md", "tool_call_id": "c1"},
    ]


# Stream


async def test_streams_reasoning_and_content_then_finishes_with_usage() -> None:
    events = await collect(adapter(Server(ok(*ANSWER))))

    assert events == [
        ReasoningDelta("think"),
        ContentDelta("12 Nm"),
        Finished(FinishReason.STOP, Usage(12, 5)),
    ]


async def test_joins_tool_calls_split_over_chunks() -> None:
    server = Server(
        ok(
            chunk(
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "a",
                            "function": {"name": "list_documents", "arguments": '{"fol'},
                        }
                    ]
                }
            ),
            chunk(
                {
                    "tool_calls": [
                        {
                            "index": 1,
                            "id": "b",
                            "function": {"name": "read_document", "arguments": ""},
                        }
                    ]
                }
            ),
            chunk({"tool_calls": [{"index": 0, "function": {"arguments": 'der": ""}'}}]}),
            chunk({"tool_calls": [{"index": 1, "function": {"arguments": '{"path": "a.md"}'}}]}),
            chunk(finish="tool_calls"),
        )
    )

    events = await collect(adapter(server))

    assert events == [
        ToolCallRequested(ToolCall("a", "list_documents", '{"folder": ""}')),
        ToolCallRequested(ToolCall("b", "read_document", '{"path": "a.md"}')),
        Finished(FinishReason.TOOL_CALLS),
    ]


async def test_finishes_without_usage_when_the_server_does_not_report_it() -> None:
    events = await collect(adapter(Server(ok(chunk({"content": "x"}), chunk(finish="stop")))))

    assert events[-1] == Finished(FinishReason.STOP, None)


async def test_reports_the_length_limit() -> None:
    events = await collect(adapter(Server(ok(chunk({"content": "x"}), chunk(finish="length")))))

    assert events[-1] == Finished(FinishReason.LENGTH, None)


async def test_streams_a_refusal() -> None:
    events = await collect(adapter(Server(ok(chunk({"refusal": "no"}), chunk(finish="stop")))))

    assert events == [Refused("no"), Finished(FinishReason.STOP)]


async def test_ignores_empty_deltas() -> None:
    server = Server(ok(chunk({"content": "", "reasoning_content": ""}), chunk(finish="stop")))

    assert await collect(adapter(server)) == [Finished(FinishReason.STOP)]


# Failures and retries


async def errors_of(server: Server, sleeps: Sleeps | None = None) -> ModelError:
    with pytest.raises(ModelError) as excinfo:
        await collect(adapter(server, sleeps))
    return excinfo.value


async def test_retries_a_server_error_before_the_stream() -> None:
    server = Server(httpx2.Response(503), ok(*ANSWER))
    sleeps = Sleeps()

    events = await collect(adapter(server, sleeps))

    assert len(server.requests) == 2
    assert sleeps.seconds == [0.5]
    assert events[-1] == Finished(FinishReason.STOP, Usage(12, 5))


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
async def test_gives_up_after_three_attempts(status: int) -> None:
    server = Server(*(httpx2.Response(status) for _ in range(3)))
    sleeps = Sleeps()

    error = await errors_of(server, sleeps)

    assert error.reason is ModelErrorReason.UNAVAILABLE
    assert error.status == status
    assert len(server.requests) == 3
    assert sleeps.seconds == [0.5, 1.0]


@pytest.mark.parametrize(
    "failure",
    [
        lambda: httpx2.ConnectError("refused"),
        lambda: httpx2.ConnectTimeout("slow"),
    ],
)
async def test_retries_a_connection_failure(failure: Callable[[], Exception]) -> None:
    server = Server(failure(), ok(*ANSWER))

    events = await collect(adapter(server))

    assert len(server.requests) == 2
    assert events[-1] == Finished(FinishReason.STOP, Usage(12, 5))


async def test_connection_failures_on_every_attempt_make_the_model_unavailable() -> None:
    server = Server(*(httpx2.ConnectError("refused") for _ in range(3)))

    error = await errors_of(server)

    assert error.reason is ModelErrorReason.UNAVAILABLE
    assert error.status is None
    assert len(server.requests) == 3


async def test_a_read_timeout_before_the_stream_is_not_retried() -> None:
    # The server may still be busy with the prompt; a retry would load it twice.
    server = Server(httpx2.ReadTimeout("no answer"))

    error = await errors_of(server)

    assert error.reason is ModelErrorReason.UNAVAILABLE
    assert len(server.requests) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404])
async def test_a_rejected_request_is_not_retried(status: int) -> None:
    server = Server(httpx2.Response(status, text="details"))

    error = await errors_of(server)

    assert error.reason is ModelErrorReason.REJECTED
    assert error.status == status
    assert len(server.requests) == 1


async def test_a_broken_chunk_is_a_protocol_error() -> None:
    server = Server(httpx2.Response(200, content=b"data: {not json\n\n"))

    assert (await errors_of(server)).reason is ModelErrorReason.PROTOCOL


async def test_a_stream_without_a_finish_reason_is_a_protocol_error() -> None:
    server = Server(ok(chunk({"content": "x"})))

    assert (await errors_of(server)).reason is ModelErrorReason.PROTOCOL


async def test_an_unknown_finish_reason_is_a_protocol_error() -> None:
    server = Server(ok(chunk(finish="content_filter")))

    assert (await errors_of(server)).reason is ModelErrorReason.PROTOCOL


async def test_a_failure_after_the_first_chunk_interrupts_without_retry() -> None:
    first = sse(chunk({"content": "12"}), done=False)
    server = Server(httpx2.Response(200, stream=BrokenStream(first)), ok(*ANSWER))
    received: list[ChatEvent] = []

    with pytest.raises(ModelError) as excinfo:
        async for event in adapter(server).stream(QUESTION, max_tokens=100):
            received.append(event)

    assert excinfo.value.reason is ModelErrorReason.INTERRUPTED
    assert received == [ContentDelta("12")]
    assert len(server.requests) == 1


async def test_a_failure_after_the_headers_but_before_the_first_chunk_is_unavailable() -> None:
    server = Server(httpx2.Response(200, stream=BrokenStream(b"")))

    error = await errors_of(server)

    assert error.reason is ModelErrorReason.UNAVAILABLE
    assert len(server.requests) == 1


async def test_the_error_message_holds_no_url_or_body() -> None:
    server = Server(httpx2.Response(401, text="invalid key " + FAKE_KEY))

    error = await errors_of(server)

    assert str(error) == "rejected (HTTP 401)"


# Logging


def llm_records(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "docassist.llm"]


async def test_logs_model_latency_and_tokens(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="docassist.llm"):
        await collect(adapter(Server(ok(*ANSWER))))

    [record] = llm_records(caplog)
    for field in (
        f"model={MODEL}",
        "latency_ms=",
        "input_tokens=12",
        "output_tokens=5",
        "finish=stop",
        "attempts=1",
    ):
        assert field in record


async def test_logs_a_failed_request(caplog: pytest.LogCaptureFixture) -> None:
    server = Server(*(httpx2.Response(503) for _ in range(3)))

    with caplog.at_level(logging.INFO, logger="docassist.llm"), pytest.raises(ModelError):
        await collect(adapter(server))

    [record] = llm_records(caplog)
    assert "finish=unavailable" in record
    assert "attempts=3" in record


async def test_logs_neither_messages_nor_the_key(caplog: pytest.LogCaptureFixture) -> None:
    server = Server(ok(*ANSWER))
    model = adapter(server, headers={"Authorization": f"Bearer {FAKE_KEY}"})

    with caplog.at_level(logging.DEBUG):
        await collect(model)

    assert server.requests[0].headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert FAKE_KEY not in caplog.text
    assert PRIVATE_TEXT not in caplog.text


# Client


def test_creates_a_client_with_timeouts_and_without_a_key() -> None:
    client = create_client(BASE_URL, api_key=None, read_timeout=42)

    assert client.base_url == httpx2.URL(BASE_URL)
    assert client.timeout.connect == 5
    assert client.timeout.read == 42
    assert "Authorization" not in client.headers


def test_creates_a_client_that_sends_the_key() -> None:
    client = create_client(BASE_URL, api_key=FAKE_KEY, read_timeout=120)

    assert client.headers["Authorization"] == f"Bearer {FAKE_KEY}"
