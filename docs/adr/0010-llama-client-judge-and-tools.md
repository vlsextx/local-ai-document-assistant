# ADR-0010: llama-server client, answer judge and the first agent tools

- Status: accepted
- Date: 2026-12-20

## Context

The core gets its first model calls. [ADR-0008](0008-model-layer-and-agent-loop.md) fixes the model layer (one `llama-server` on `127.0.0.1`, the core only connects) and the rules of the agent loop; [ADR-0009](0009-architecture-and-ai-boundary.md) fixes the port `ChatModelPort` and says the adapter comes with the agent loop. Open questions: which HTTP client, how the client handles failures, where strictly structured model output is worth it, and which tools the agent gets before the index exists.

A probe against the reference model (`tmp/probe/`, 2026-12-20) showed that `llama-server` accepts `response_format` with a JSON Schema for a reasoning model: the reasoning streams separately (`reasoning_content`) and the answer is valid JSON for the schema.

## Decision

### Client of llama-server

- **`httpx2` directly**, with our own parser of the server-sent events of the OpenAI-compatible chat API (`/v1/chat/completions`, `stream: true`). It reads `reasoning_content`, which is a `llama-server` field, and makes the retry policy explicit. `httpx2` was already locked as a test dependency (Starlette's `TestClient`); it becomes a runtime dependency.
- **Timeouts:** connect 5 s; read (the longest gap between two chunks) from the settings, default 120 s: prompt processing of a long context can take ~25 s per 30k tokens before the first chunk (ADR-0008).
- **Retries** only before the first chunk of the response, up to 3 attempts with exponential backoff (0.5 s, 1 s): connection errors, connect timeouts, `429`, `500`, `502`, `503`, `504`. Any other `4xx` fails at once. A failure after the first chunk is not retried: part of the turn was already streamed to the user (FR-17, FR-20 give the user retry and continue).
- **`max_tokens` is required** by the port (ADR-0008, LLM10).
- **Every request is logged** with `model`, `latency_ms`, `input_tokens`, `output_tokens`, the finish reason and the number of attempts; never messages, tool arguments, keys or URLs with credentials.
- **The model address must be a loopback address** (`127.0.0.1`, `::1`, `localhost`); the settings refuse any other host. The core then cannot send document data to another machine through the model client, whatever the configuration (QA-8).

### Strict structured output: the answer judge

- The judge rates an answer of the agent for the eval set (QA-7; experiments 3 and 4 in ADR-0008): given the question, the fragments and the answer, the model returns a verdict, the fragments the answer relies on, unsupported claims, whether general knowledge is marked, and its reasoning.
- The output schema is a Pydantic model; its JSON Schema goes to `llama-server` as `response_format` (constrained decoding). Invariants that JSON Schema cannot express are checked in the domain: cited fragment ids exist among the given fragments (after the tolerant normalization of ADR-0008), and the verdict agrees with the list of unsupported claims.
- Invalid output (not JSON, schema or invariant violated) is retried with the validation error sent back to the model, at most 2 more times; then the judge raises a typed error. A refusal and a truncated answer (`length`) are not retried.
- **The answer of the agent stays streamed text**, not JSON: FR-15 streams it as it is generated, and ADR-0008 parses its citations tolerantly and takes the sources from the read fragments.

### First agent tools and the agent loop

- Until the index exists, the agent reads one document location directly: `list_documents` (Markdown files in the location) and `read_document` (blocks of one Markdown file, optionally under one heading), both through the file sandbox. Each returned fragment carries a citation token (ADR-0008). Search and fragment tools of FR-11 replace them when the index is written.
- Tools are an allowlist; arguments are validated with a Pydantic model per tool before the tool runs; tool output is truncated. An unknown tool, invalid arguments or a refused path become a structured error in the tool result, which the model and the user see; they do not stop the turn.
- Step limit and the forced final answer are those of ADR-0008 (8 steps, `tool_choice: none` on the last).
- The first user of the loop is a command `docassist ask` that streams reasoning, tool calls and the answer to the terminal. The API and the GUI get the loop with sessions and user identity (FR-12, ADR-0005).

## Consequences

- `httpx2` is a runtime dependency of the core; the domain contract of `import-linter` forbids it.
- The port `ChatModelPort` gains an optional output schema, a refusal event and token usage in `Finished` ([ADR-0009](0009-architecture-and-ai-boundary.md) is updated).
- The core gets the application layer that ADR-0009 planned: `docassist.app` holds the agent loop, the tool registry and the judge.
- The tools read files directly for now, which is slow on large locations; they are a bridge to the index, not the final tool set.
- Rules of ADR-0008 not covered yet: the answer language, tolerant citation parsing in answers, and the context budget per turn. They come with the session and evals work.

## Rejected alternatives

- **The `openai` SDK.** Its types do not include `reasoning_content`, its retry policy is built in and hidden, and it adds `httpx` next to `httpx2`.
- **A cloud model, hybrid routing, a PII redactor before cloud calls.** Breaks QA-8: document data never leaves the machines the user controls.
- **The agent's answer as JSON.** Breaks streaming (FR-15) and the citation design of ADR-0008.
- **A query-analysis call before the agent** (answer language, search queries). One more model call per question (QA-3); the agent already decides whether to search.
- **A note card per document at indexing** (tags, summary). Not in the requirements and costs indexing time (QA-5).
