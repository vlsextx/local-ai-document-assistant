# ADR-0009: Core layers and the AI boundary

- Status: accepted
- Date: 2026-12-14

## Context

The core (`core/src/docassist/`) has an HTTP API (`api.py`), a command line entry point (`cli.py`) and the Markdown parser (`parsing/`), whose document model is shared with the future PDF parsers. In weeks 3–4 it gets its AI parts: a client of `llama-server` (OpenAI-compatible API) for the chat model, embeddings and the reranker ([ADR-0008](0008-model-layer-and-agent-loop.md)), the agent loop, indexing and search. The model is a setting and may be replaced, so the logic that uses it must not depend on one HTTP client or SDK. Nothing in the core stops a module from importing any other today.

## Decision

The core has four layers; a module imports only from its own layer or the layers below. The application layer and the adapters share a level and do not import each other: the entry point plugs adapters into use cases through the ports.

| Layer | Package | Content |
|---|---|---|
| Entry points | `docassist.cli` | Starts the core |
| Edge | `docassist.api`, `docassist.config` | HTTP API (FastAPI), settings (pydantic-settings); independent of each other |
| Application, adapters | `docassist.app`, `docassist.adapters` | Use cases: the agent loop, the tool registry, the answer judge (`app`, added by [ADR-0010](0010-llama-client-judge-and-tools.md); may use pydantic to validate model output). Implementations that touch the outside world: parsers (`adapters.parsing`), file access (`adapters.files`), agent tools (`adapters.tools`), the `llama-server` client (`adapters.llm`) |
| Domain | `docassist.domain` | Document model, ports, rules. **Standard library only** |

- The domain imports no third-party package, not even pydantic: no `fastapi`, `starlette`, `uvicorn`, `pydantic`, `pydantic_settings`, `httpx`, `httpx2`, `markdown_it`, `mdit_py_plugins`. Validation of outside data happens at the edge.
- The AI boundary is a port in the domain, `docassist.domain.chat.ChatModelPort` (a `typing.Protocol`): `stream(messages, *, tools, tool_choice, max_tokens)` returns an async iterator of events: reasoning text, answer text, a tool call, and the end of the turn with its reason (`stop`, `tool_calls`, `length`). It streams from the start, because reasoning and answers are shown as they are generated (FR-15) and `length` is the "too long" event (FR-17). `tool_choice="none"` forces the final answer on the last agent step (ADR-0008). Added by ADR-0010: an optional JSON Schema for the output (constrained decoding), a refusal event, and token usage in the end event.
- The `llama-server` adapter comes with the agent loop ([ADR-0010](0010-llama-client-judge-and-tools.md)). The port has a fake in `core/tests/fakes.py` that replays scripted events and records the requests; it lives with the tests, not in the product code.
- Ports for embeddings and the reranker follow the same pattern when the search module is written. Use cases live in the application layer (`docassist.app`), added with the first one (ADR-0010).
- The rules are checked by `import-linter` in `just lint` (contracts in `core/pyproject.toml`), so a forbidden import fails `just check` and CI.

## Consequences

- The agent loop is tested against the fake, without `llama-server` and without network (AGENTS.md test rules).
- Replacing the model server or its protocol touches one adapter, not the agent loop.
- The domain types are dataclasses, so data from the outside world is converted at the edge (pydantic → domain types). This costs some mapping code.
- The port follows the shape of the OpenAI chat API (messages, tools, `tool_choice`). A server with a different shape needs a translating adapter.
- The document model moved from `docassist.parsing` to `docassist.domain.document`, and the Markdown parser to `docassist.adapters.parsing`.

## Rejected alternatives

- **An LLM framework as the boundary (LangChain, LiteLLM).** A large dependency for one model server that we control; its abstractions change often, and it would leak its types into the domain. The port is a few lines.
- **The OpenAI SDK types in the domain.** Simple at first, but the domain would depend on an SDK and its release cycle, and the fake would have to build SDK objects.
