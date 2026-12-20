# Spec: Agent loop and the first tools

The agent answers a question in several steps: the model calls read-only tools, the core runs them inside one document location and returns their results, and the model answers with citations ([ADR-0008](../adr/0008-model-layer-and-agent-loop.md), FR-11). Until the index exists, the tools read Markdown files directly through the file sandbox ([ADR-0010](../adr/0010-llama-client-judge-and-tools.md)). The command `docassist ask` streams the turn to the terminal.

## Scope

In scope: the tool port, the tools `list_documents` and `read_document`, the tool registry, the agent loop with its step limit, the command `docassist ask`.

Out of scope (later): search tools on the index (FR-8, FR-11); sessions and follow-ups (FR-12, FR-21); the answer language rule and tolerant citation parsing in answers (ADR-0008); the context budget per turn; delimiters around fragments (LLM01, measured in the eval set); PDF files; the API endpoint and the GUI.

## Contract

### Domain (`docassist.domain.agent`)

```python
@dataclass(frozen=True)
class SourceRef:                 # where a fragment comes from (FR-10)
    path: str                    # relative to the location, with `/`
    heading_path: tuple[str, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class Passage:
    source: SourceRef
    text: str


@dataclass(frozen=True)
class ToolOutput:
    text: str = ""                           # plain result, for example a list of files
    passages: tuple[Passage, ...] = ()       # document fragments; the registry gives them citation ids


class ToolError(Exception):                  # an expected failure the model and the user see
    code: str                                # "invalid_arguments", "access_denied", "not_found", "parse_failed"
    detail: str                              # short, without file content


class Tool(Protocol):
    @property
    def spec(self) -> ToolSpec: ...
    async def run(self, arguments: str) -> ToolOutput: ...   # arguments: JSON text from the model


@dataclass(frozen=True)
class CitedSource:
    id: str                      # "S1", "S2", ... in the order the fragments were returned
    source: SourceRef


@dataclass(frozen=True)
class ToolStarted:
    call: ToolCall


@dataclass(frozen=True)
class ToolFinished:
    call_id: str
    name: str
    content: str                 # exactly what the model gets as the tool message
    error: str | None            # the error code, or None


class AgentFinishReason(StrEnum):
    ANSWERED = "answered"
    TOO_LONG = "too_long"        # a request reached max_tokens (FR-17)
    STEP_LIMIT = "step_limit"    # the model still called tools on the last step
    REFUSED = "refused"


@dataclass(frozen=True)
class AgentFinished:
    reason: AgentFinishReason
    sources: tuple[CitedSource, ...]
    usage: Usage                 # summed over the requests of the turn


type AgentEvent = ReasoningDelta | ContentDelta | Refused | ToolStarted | ToolFinished | AgentFinished
```

### Tool registry (`docassist.app.tools`)

```python
class ToolRegistry:
    def __init__(self, tools: Sequence[Tool], *, max_output_chars: int = 6000) -> None: ...
    @property
    def specs(self) -> tuple[ToolSpec, ...]: ...
    async def run(self, call: ToolCall) -> tuple[str, str | None, tuple[CitedSource, ...]]: ...
    # (content for the tool message, error code or None, new cited sources)
```

### Agent loop (`docassist.app.agent`)

```python
def run_agent(
    model: ChatModelPort,
    registry: ToolRegistry,
    question: str,
    *,
    max_steps: int = 8,
    max_tokens: int = 8192,
) -> AsyncIterator[AgentEvent]: ...
```

### Tools (`docassist.adapters.tools`)

| Tool | Arguments (Pydantic, extra fields forbidden) | Output |
|---|---|---|
| `list_documents` | `folder: str = ""` (relative, at most 255 characters), `limit: int = 50` (1..200) | Text: one path per line, sorted; `... and N more` if cut; `(no Markdown files)` if there are none |
| `read_document` | `path: str` (relative, at most 255 characters, ends with `.md`), `heading: str \| None = None` (at most 200 characters), `max_blocks: int = 20` (1..50) | Passages: the blocks of the file, or only those under a heading whose title contains `heading` (case-insensitive), at most `max_blocks`; text `N more blocks not shown` if cut, `(no blocks under that heading)` if none match |

Both take a `FileSandbox` of one location. `list_documents` uses `FileSandbox.list_files` ([file sandbox spec](file-sandbox.md)) with the suffix `.md`.

### Rules

1. **Argument validation before running:** the arguments must be a JSON object valid for the tool's model. A path or folder that is absolute, has a drive or contains a `..` segment is refused here, before the sandbox sees it. A failure raises `ToolError("invalid_arguments", <field and message, without the input value>)`.
2. **Errors of the sandbox and parser become visible tool errors:** `AccessDeniedError` → `ToolError("access_denied", <reason>)`; a missing file → `not_found`; `ParseError` → `parse_failed`. Other exceptions propagate (they are bugs).
3. **Allowlist:** the registry runs only tools it was given. An unknown name gives the tool message `{"error": "unknown_tool", "detail": "<name>", "allowed": [...]}` (name cut to 64 characters); a `ToolError` gives `{"error": <code>, "detail": <detail>}`. Neither stops the turn.
4. **Rendering and citations:** each passage gets the next id of the turn (`S1`, `S2`, …) and is rendered as `[S<n>] <path> > <heading path> (lines <a>-<b>)` and its text on the following lines. Passages are added whole while the result fits in `max_output_chars`; the rest are dropped with a line `[N more fragments not shown]` and get no id. Plain text longer than the limit is cut with `[truncated: N more characters]`. Only shown passages become cited sources.
5. **Steps:** each step is one model request with the registry's tools. Steps `1..max_steps-1` use `tool_choice="auto"`; the last uses `"none"` and the system prompt already tells the model that the last step must answer from what was found.
6. **A step ends** with the port's `Finished`:
   - `tool_calls`: the loop yields `ToolStarted`, runs the call, yields `ToolFinished` for each call in order, adds the assistant message (with its tool calls) and the tool messages, and goes to the next step. On the last step this is `AgentFinished(STEP_LIMIT)` and no tool runs.
   - `stop`: `AgentFinished(ANSWERED)`. `length`: `AgentFinished(TOO_LONG)`. After a `Refused` event: `AgentFinished(REFUSED)`.
   - A stream that ends without `Finished` breaks the port's contract: `ModelError(PROTOCOL)`, not a silent answer.
7. **Pass-through:** `ReasoningDelta`, `ContentDelta` and `Refused` are yielded as they arrive. `AgentFinished.sources` lists every cited source of the turn; `usage` sums the usage of each request (missing usage counts as zero).
8. **System prompt:** answer only from the fragments and cite them with their `[S<n>]` tokens; mark general knowledge as such; say when the documents do not answer the question; call tools only when the answer needs the documents.

### Command

`docassist ask --root DIR QUESTION` builds the sandbox for `DIR`, the tools, the registry and the `llama-server` client from the settings, runs the loop and prints as events arrive: reasoning to stderr (dimmed when stderr is a terminal), `-> <tool>(<arguments>)` and `<- <first line of the result or the error>` to stderr (ASCII, so a Windows console in a legacy code page can print them), the answer to stdout, and at the end the sources (`[S1] path > heading (lines a-b)`) and the finish reason. Exit code `0` for `answered`, `1` otherwise; a `ModelError` prints its reason and exits with `2`. The request metrics come from the adapter's log on stderr.

## Constraints

- `domain.agent` is standard library only; `app` imports the domain and pydantic, not the adapters; `adapters.tools` imports the sandbox, the parser and the domain, not `app`.
- The core logs no question, tool argument, tool result or answer text.

## Implementation steps

1. File sandbox: `list_files` ([spec](file-sandbox.md)).
2. Tools: tests (red), then `list_documents` and `read_document` (green).
3. Registry: tests (red), then the registry (green).
4. Agent loop: tests against `FakeChatModel` and fake tools (red), then the loop (green).
5. Command `docassist ask` and `docassist judge`; README and `.env.example`. `docassist` without a command still starts the service.

## Tests

- Tools, on files under `tmp_path`. Normal: list the root and a folder; read a whole file; read under a heading; `max_blocks`. Boundary: `limit=1` with more files; an empty folder; a heading that matches nothing (empty result, not an error). Invalid: arguments not JSON, not an object, an extra field, `limit=0`, `path` not ending with `.md`, `../x.md`, `/etc/x.md`, `C:/x.md`, a missing file → `not_found`, a file the sandbox denies (`id_rsa.md` matches `id_rsa*`) → `access_denied`, a file that is not UTF-8 → `parse_failed`.
- Registry: a known tool runs; an unknown tool → `unknown_tool` with the allowlist; a `ToolError` → its code; passages get ids `S1…` across two calls of one turn; the output limit drops whole passages and cuts text; an unexpected exception propagates.
- Agent loop, with the fake model and fake tools:
  - an answer without tools → one request with `tool_choice="auto"`, `ANSWERED`, no sources;
  - one tool call, then an answer → two requests; the second has the assistant message with the tool call and the tool message; events in order `ToolStarted`, `ToolFinished`, deltas, `AgentFinished` with the sources;
  - an unknown tool → the error goes back to the model and the turn goes on;
  - tool calls on every step → `max_steps` requests, the last with `tool_choice="none"`, `STEP_LIMIT`, and the tool of the last step does not run;
  - `length` → `TOO_LONG`; a refusal → `REFUSED`; usage summed over the requests; a `ModelError` propagates.
