# Spec: llama-server client

The adapter of the chat-model port to `llama-server` ([ADR-0008](../adr/0008-model-layer-and-agent-loop.md), [ADR-0009](../adr/0009-architecture-and-ai-boundary.md), [ADR-0010](../adr/0010-llama-client-judge-and-tools.md)). It streams one model turn over the OpenAI-compatible chat API, retries transient failures before the stream starts, and logs latency and token usage.

## Scope

In scope: the port changes, the settings of the model client, the adapter `docassist.adapters.llm`.

Out of scope: embeddings and the reranker (their ports come with search); starting `llama-server` (FR-F6); checking at start that the server serves the configured model (comes with the index status, FR-14). Logging the optional `timings` of `llama-server` (in the usage chunk: `prompt_ms`, `predicted_per_second`, `cache_n` and others; not part of the OpenAI API) for the latency evals (QA-3); found by the probe of 2026-12-20.

## Contract

### Port (`docassist.domain.chat`), changes

```python
@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Refused:              # the model refused; text is its explanation
    text: str


@dataclass(frozen=True)
class Finished:
    reason: FinishReason
    usage: Usage | None = None      # None when the server did not report it


type ChatEvent = ReasoningDelta | ContentDelta | ToolCallRequested | Refused | Finished


class ModelErrorReason(StrEnum):
    UNAVAILABLE = "unavailable"     # no connection, or transient errors after all attempts
    REJECTED = "rejected"           # the server refused the request (4xx other than 429)
    INTERRUPTED = "interrupted"     # the stream failed after its first chunk
    PROTOCOL = "protocol"           # the stream is not what the API promises


class ModelError(Exception):
    reason: ModelErrorReason        # str(error) is the reason and, if any, the HTTP status


class ChatModelPort(Protocol):
    def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_tokens: int,
        response_schema: Mapping[str, object] | None = None,   # JSON Schema of the answer
    ) -> AsyncIterator[ChatEvent]: ...
```

### Settings (`docassist.config.Settings`), additions

| Setting | Variable | Default | Rule |
|---|---|---|---|
| `llama_url` | `DOCASSIST_LLAMA_URL` | `http://127.0.0.1:9931` | The host must be loopback: `127.0.0.1` (or any `127.x.y.z`), `::1` or `localhost`; anything else is a validation error |
| `llama_model` | `DOCASSIST_LLAMA_MODEL` | `Qwen3.5-9B-DeepSeek-V4-Flash-MTP` | Not empty |
| `llama_timeout_seconds` | `DOCASSIST_LLAMA_TIMEOUT_SECONDS` | `120` | `0 < value <= 600`; the read timeout (longest gap between two chunks) |

### Adapter (`docassist.adapters.llm`)

```python
class LlamaChatModel:          # implements ChatModelPort
    def __init__(
        self,
        client: httpx2.AsyncClient,          # base_url, timeouts and the key are set on the client
        *,
        model: str,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,   # injected in tests
    ) -> None: ...


def create_client(url: str, *, api_key: str | None, read_timeout: float) -> httpx2.AsyncClient: ...
# connect timeout 5 s; `Authorization: Bearer <key>` only when a key is set
```

### Rules

1. **Request:** `POST /v1/chat/completions` with `model`, `messages` (role, content, `tool_calls` of assistant messages, `tool_call_id` of tool messages), `stream: true`, `stream_options: {"include_usage": true}` and `max_tokens`. `tools` (as `{"type": "function", "function": {...}}`) and `tool_choice` only when there are tools. `response_format: {"type": "json_schema", "json_schema": {"name": "output", "strict": true, "schema": ...}}` only when `response_schema` is given.
2. **Stream:** lines `data: <json>` until `data: [DONE]`. In each chunk's `choices[0].delta`: `reasoning_content` → `ReasoningDelta`; `content` → `ContentDelta`; `refusal` → `Refused`; `tool_calls` are collected by `index` (the first part has `id` and `function.name`, the `arguments` parts are joined). Empty strings make no event.
3. **End of the turn:** `finish_reason` `stop`, `tool_calls` or `length` is remembered; the collected tool calls are yielded as `ToolCallRequested` in index order, then `Finished(reason, usage)` after `[DONE]` (usage from the chunk that has `usage`, `prompt_tokens` → `input_tokens`, `completion_tokens` → `output_tokens`). Another finish reason, a stream without one, or a chunk that is not valid JSON raises `ModelError(PROTOCOL)`.
4. **Retries**, only before the first chunk: connection errors and connect timeouts, statuses `429`, `500`, `502`, `503`, `504`. At most 3 attempts; waits 0.5 s and 1 s between them. After the last attempt: `ModelError(UNAVAILABLE)`. Any other non-2xx status: `ModelError(REJECTED)` at once, without retry.
5. **After the first chunk** a network error or a read timeout raises `ModelError(INTERRUPTED)`, without retry. Events already yielded stay with the caller. Before the first chunk, a read timeout or another network error on an open connection raises `ModelError(UNAVAILABLE)` at once: the server may still be busy with the prompt, and a retry would load it twice.
6. **Logging:** one `INFO` record per request on the logger `docassist.llm`, after the stream ends or fails: `model`, `latency_ms` (from the first attempt to the end), `input_tokens`, `output_tokens`, `finish` (or the error reason), `attempts`. Never messages, arguments, the key or headers.
7. The error message holds the reason and the HTTP status only, not the URL, the body or the key.

## Constraints

- Dependencies: `httpx2` (moved from the dev group to the runtime dependencies); `domain` stays standard library only (`httpx2` is added to its forbidden list).
- `adapters.llm` does not import `docassist.config`: the entry point reads the settings and passes plain values (`get_secret_value()` only there).
- Tests use `httpx2.MockTransport`, no network.

## Implementation steps

1. Settings: tests for the new settings and the loopback rule (red), then the settings (green).
2. Port: `Usage`, `Refused`, `Finished.usage`, `ModelError`, `response_schema`; the fake records `response_schema` and replays `Refused`.
3. Adapter: tests against `MockTransport` (red), then the adapter (green).

## Tests

- Settings. Normal: defaults; `127.0.0.1`, `127.0.0.2`, `localhost`, `[::1]`. Invalid: `192.168.1.5`, `0.0.0.0`, `example.com`, `127.0.0.1.nip.io`, `http://user@10.0.0.1`; timeout `0`, `-1`, `601`; empty model. Boundary: timeout `600`.
- Request body: plain turn; with tools and `tool_choice`; with a schema; message with tool calls and a tool message.
- Stream: reasoning then content; a tool call split over several chunks, two tool calls; usage after the finish chunk; no usage → `usage is None`; `length`; a refusal.
- Failures: `503` then `200` (2 attempts, one wait of 0.5 s); `429` three times → `UNAVAILABLE`, waits `[0.5, 1.0]`; connection error then `200`; `400`, `401`, `403`, `404` → `REJECTED` after one attempt; a broken JSON chunk → `PROTOCOL`; a stream without a finish reason → `PROTOCOL`; an error after the first chunk → `INTERRUPTED`, one attempt, earlier events yielded; a read timeout before the first chunk → `UNAVAILABLE`, one attempt.
- Logging: the record has the fields of rule 6; neither the message text nor a fake key appears in any record.
