# local-ai-document-assistant

This project belongs to the **Offline-First Research & Note Copilot** track.

The local-ai-document-assistant helps with semantic search through PDF and Markdown files. It works fully offline on a local model; no data leaves the machines you control.

## Why this tool

### The problem: full-text search finds words, not meaning

When you search your own PDFs and Markdown notes, you often remember the idea but not the exact wording.

- **Same meaning, different words.** A note about "burnout after the release" does not show up for the query "why was the team exhausted in spring". Semantic search matches by meaning and intent, not by keywords.
- **Questions that span several documents.** Comparing documents or drawing a conclusion from them usually means opening files one by one, copying fragments and comparing them by hand. The assistant answers such questions across documents in one query, and nothing has to be exported or uploaded anywhere to do it.
- **Answers you can check.** Every answer points to the source documents and the exact fragments it is based on.

### Why it must work fully offline

- **The documents are private.** Personal notes, journals, research drafts and confidential work documents must not leave the machines you control. Uploading them to a third-party service is risky and often not allowed.
- **The conversation history is private too.** Cloud assistants usually keep chat sessions on their servers, where they may be reviewed or used for training. Here, sessions are stored only on your own computer or on the host your family or group runs, and nobody outside can see them.

### Who it is for

A person, a family or a small project group whose members have no secrets from each other, with a large collection of documents, for example:

- notes and thoughts collected during research;
- personal journals;
- reference books and e-books;
- recipes;
- process descriptions and internal how-tos.

### Scenarios

- **Recall.** A researcher remembers an argument read months ago, but not the file or the wording. They describe it in their own words and get the passage with a reference to the source document.
- **Compare.** "How do these two papers differ in their approach to X?" The assistant answers using both documents and shows which fragments it relied on.
- **Reflect.** "When did I last write about feeling stuck, and what helped?" The question runs over a private journal that would never be uploaded to a cloud service.
- **Look up a process.** A new member of a project group asks "How do we prepare a quarterly report?" and gets an answer from the group's how-tos, with links to the relevant fragments.

### Where it is a poor fit

- **Frequently auto-generated files.** Large sets of files that are generated often and in bulk, such as build output, logs or generated code, have to be re-indexed after every change, so the index is always behind.
- **Exact lookups.** To find a specific identifier, error code or literal phrase, regular full-text search (for example, `grep`) is faster and more reliable.

## Roadmap

### Weeks 1–2: foundation

- [x] Choose the stack and set up the project skeleton.
- [ ] Deterministic parsing layer for PDF and Markdown files.
- [ ] Chunking of parsed documents.
- [ ] Local storage for documents, chunks and sessions.
- [ ] TDD workflow with unit and integration tests.
- [ ] Security: safe handling of untrusted files and no network access for document data.

### Weeks 3–5: search and answers

- [ ] Local models and embeddings (llama.cpp `llama-server`).
- [ ] Hybrid RAG: full-text search (BM25) + vector search + reranking.
- [ ] MCP server that gives local clients access to the knowledge base.
- [ ] Evals on a test set of documents.
- [ ] Privacy and resource usage optimization.

## Development

Commands, prerequisites and the rules for contributors and coding agents are in [AGENTS.md](AGENTS.md). Settings of the core, such as the `llama-server` address and API key, are environment variables: copy [core/.env.example](core/.env.example) to `core/.env` to set them locally.

### Running with a local model

The core talks only to a `llama-server` on the same machine ([ADR-0008](docs/adr/0008-model-layer-and-agent-loop.md), [ADR-0010](docs/adr/0010-llama-client-judge-and-tools.md)); there is no cloud model, and the settings refuse a model address that is not loopback. Start `llama-server` with the chat model, then set `DOCASSIST_LLAMA_URL`, `DOCASSIST_LLAMA_MODEL` and, if the server needs one, `DOCASSIST_LLAMA_API_KEY` (see [core/.env.example](core/.env.example)).

```sh
# Ask a question about the Markdown files of one folder; the answer streams to stdout,
# reasoning, tool calls and request metrics (model, latency_ms, tokens) to stderr.
uv run --directory core docassist ask --root path/to/notes "How long is the warranty?"

# Judge an answer for the eval set: a JSON file with question, fragments and answer.
uv run --directory core docassist judge path/to/case.json
```

### Tests without a model

`just check` needs no model, no API key and no network: the model is replaced by a fake that replays scripted turns (`core/tests/fakes.py`), and the `llama-server` client is tested against a mock transport.
