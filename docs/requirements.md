# Requirements and constraints

Status: **draft**. Items marked **TBD** are open and must be decided before the stack ADR.

This document lists what drives the architecture. Product motivation and scenarios are in the [README](../README.md).

## 1. Deployment modes

The tool works like a game with a dedicated server: one can play alone, let authorized friends join, leave the game while the server keeps running, or shut the server down.

| Mode | Where the core runs | Where documents are | Who connects |
|---|---|---|---|
| **Standalone** | This computer | Local folders and/or NAS share (set in settings) | Only the local GUI and local MCP clients |
| **Host** | This computer (the most powerful one at home) | Local folders and/or NAS share | Local clients plus authorized remote clients on the LAN |
| **Client** | A remote host | On the host side | This computer runs only the GUI and connects to a host |

- **DM-1.** The core (indexing, search, LLM orchestration, storage) runs as a separate process that keeps working after the GUI is closed.
- **DM-2.** The user can explicitly stop the core.
- **DM-3.** The user can switch between Standalone/Host and Client in the GUI. Client mode needs only the host address and credentials.
- **DM-4.** In Host mode, only authorized users can connect. By default remote access is off.
- **DM-5.** Two ways to authorize a remote user:
  - **Fixed list:** the host owner adds users in the host settings.
  - **Pairing:** a client sends a connection request, and the host owner approves it once. A key pair is created for the client, and the host keeps the client's public key. After that the client connects with its key, and the host owner does not need to be present.
- **DM-6.** The host owner can see the list of authorized users and keys and remove any of them. A removed user loses access immediately.
- **DM-7.** In Client mode, when the host is unavailable, the GUI shows "host offline" and reconnects when the host is back. There is no local cache.

## 2. Functional requirements

### Sources and indexing

- **FR-1.** Supported formats: PDF and Markdown.
- **FR-2.** Document locations (folders) are set in settings. A location can be a local disk or a network share (NAS).
- **FR-3.** Full indexing: from scratch or rebuild of the whole index.
- **FR-4.** Incremental indexing on request. Change detection:
  - new and changed files: by modification time and size first, then by content hash;
  - moved or renamed files: same hash at a new path, so the index is reused and nothing is re-embedded;
  - deleted files: removed from the index.
- **FR-5.** Scanned PDFs (no text layer) are not supported. Indexing detects them (for example, pages with no or almost no extractable text) and does not index them.
- **FR-6.** After each indexing run, the user gets a list of notes: skipped scans, files that failed to parse, and other problems. For each file the user can add it to the exclusions or fix it (for example, run OCR outside the tool).
- **FR-7.** Exclusions: files and folders (paths or patterns) listed in settings are skipped during indexing.
- **FR-19.** PDF parser choice: a layout-aware parser (tables, multi-column text, headings) by default, and a fast parser as an option. The settings hold the default parser and overrides by path or pattern. A file the layout-aware parser fails on is indexed with the fast parser, and this is reported in the indexing notes (FR-6).

### Search and answers

- **FR-8.** Hybrid search: full-text (BM25) + vector search + reranking.
- **FR-9.** Multilingual documents and queries. English and Russian are required. A query in one language should find documents in another (cross-lingual retrieval).
- **FR-10.** Every answer cites the source documents and the exact fragments (file, page or heading, text span).
- **FR-11.** Agent mode: the LLM plans and calls tools in several steps (search, read a fragment, read neighbouring fragments, list documents, filter by location or date) before it answers.
- **FR-12.** Chat sessions are stored on the host and can be continued later. Sessions are private: each user, including the host owner, sees only their own sessions. All users search the same shared index.

### Integration

- **FR-13.** MCP server that exposes the knowledge base tools to MCP clients on the user's computer in any mode (Standalone, Host or Client), and to the agent itself. An MCP client acts as the user of that computer.
- **FR-14.** GUI: desktop app (Tauri + TypeScript frontend) with chat, sources view, index status, indexing notes and settings.
- **FR-15.** The GUI streams the model's reasoning and the answer as they are generated. The reasoning block can be collapsed and shows how long the model has been reasoning. Reasoning is shown as the model produces it; it is not cut or moved.
- **FR-16.** Tool calls and tool results are part of the session: they are stored with it and shown in the chat in order, collapsed by default.
- **FR-17.** The user can stop an answer while it is being generated, including between agent steps. What was generated before the stop stays in the session, marked as stopped. A model request that reaches the generation limit (a guard against endless loops) stops the same way, marked as too long.
- **FR-18.** The GUI is available in English and Russian; the user switches the language in the settings. Adding another language needs only a new translation file.
- **FR-20.** The user can retry the last turn (ask the same question again) and continue a stopped turn. Both stay in the session.
- **FR-21.** A follow-up question in a session can refer to earlier turns (for example "translate the answer", "make it shorter", "search more about X"). The agent may answer it from the session without a new search. Long sessions are supported but not recommended: when the session no longer fits the context budget, the core drops the oldest tool results first and tells the user; the GUI suggests starting a new session.

### Future (not in MVP)

- **FR-F1.** Add a note to a new or existing Markdown file from the chat. This makes the agent able to write, so it needs a confirmation step.
- **FR-F2.** Substitute documents: in settings, map a scanned PDF to a Markdown file with its text. The Markdown file is indexed, and answers cite the original PDF.
- **FR-F3.** DOCX support.
- **FR-F4.** Plain text files (not Markdown) in legacy encodings (for example Windows-1251), with automatic encoding detection.
- **FR-F5.** Exclusive indexing mode: chat and search are turned off, the LLM is unloaded, and indexing uses the GPU (layout analysis, embeddings). Meant for long runs, for example overnight. The spike showed that this is the main way to shorten the first full indexing of a large collection (QA-5).
- **FR-F6.** The core starts and stops `llama-server` itself, with a models preset it generates from the settings. In the MVP the user starts it and the core only connects ([ADR-0008](adr/0008-model-layer-and-agent-loop.md)).
- **FR-F7.** Markdown front matter as document metadata. All fields are stored raw (as JSON in the registry); known fields are interpreted by role: `title` and `aliases` go to full-text search, `tags`, `category` and `status` become filters, `date`, `created_at`, `updated_at` and `period` become date filters, `summary` and `entities` are indexed as text. Unknown fields are stored but not indexed. In settings, the user edits a "field → role" mapping with these defaults and can add fields. YAML is read only with a safe loader and a size limit (QA-9); a bad value gives an indexing note, not an error. The Markdown parser already returns the raw front matter text ([spec](specs/markdown-parser.md)).

## 3. Quality attributes

QA-1, QA-3 and QA-5 were revised after the spike ([spike results](spike-results.md)). QA-6 is still an initial target. The **reference machine** of the measurements: 8 CPU cores, GPU with 8 GB VRAM (RTX 2070 Super), 64 GB RAM, Windows 10.

| ID | Attribute | Target |
|---|---|---|
| QA-1 | Minimum hardware | GPU with 8 GB VRAM: a heavily quantized ~9B model with 64k context shared by two parallel requests, plus the reranker; the embedding model runs on the CPU (measured: ~51 tokens/s). RAM: **16 GB minimum, 32 GB recommended** |
| QA-2 | Collection size | Up to a few thousand documents, ~30 pages on average, a few large specifications. Design point: ~100k pages, ~200–300k chunks |
| QA-3 | Answer latency | First visible token (reasoning or answer, FR-15) within 5 s for a simple question, not counting agent steps (measured: 0.1–0.7 s). The time to the first answer token is tracked in the evals, not as a target |
| QA-4 | Search latency (retrieval only) | < 1 s at the design-point size |
| QA-5 | Full indexing time | On the reference machine, on CPU, while the chat is in use: **1,000 typical documents (~30k pages) within 24 hours; the design point within one week.** Measured: ~20–25 pages per minute with layout-aware parsing (1.9 s per page on average, up to 6 s on pages with many tables or pictures). Full indexing is a one-time cost; later runs process only changed files (FR-4), and the exclusive indexing mode (FR-F5) is expected to be much faster |
| QA-6 | Incremental scan without changes | < 1 min for the design-point collection on a NAS |
| QA-7 | Answer quality | **TBD**: target values for recall@k and citation correctness on the eval set |
| QA-8 | Privacy | Document data, embeddings and sessions never leave the hosts the user controls. The core makes no outbound internet calls with document data |
| QA-9 | Security | Untrusted files are parsed safely (resource limits, no code execution). Remote access needs authentication and an encrypted channel |
| QA-10 | Robustness | An interrupted indexing run can be resumed. The index is never left corrupted |

## 4. Constraints

- **C-1.** LLM runtime: local `llama-server` (llama.cpp). Not Ollama.
- **C-2.** GUI: Tauri with a TypeScript frontend (Angular, see [ADR-0006](adr/0006-frontend.md)).
- **C-3.** Fully offline at run time. Models are downloaded once, explicitly by the user.
- **C-4.** Target OS: Windows 10 now. Linux is required next; macOS is desirable. Code and dependencies must not be Windows-only.
- **C-5.** Timeline: 5 weeks for the roadmap in the README.

## 5. Out of scope for MVP

- Access over the internet (only LAN in Host mode).
- Sync between several hosts; several hosts indexing the same NAS.
- Per-user access rights to documents (the group has no secrets from each other). Only sessions are per user.
- OCR of scanned PDFs.
- Formats other than PDF and Markdown.
- Automatic file watching (indexing runs on request).
- Offline work in Client mode: when the host is unavailable, the client shows "host offline" and nothing else (DM-7).

## 6. Architecture drivers

These follow from the requirements above and will shape the stack ADR.

1. **Core as a headless service, GUI as a client.** DM-1 and Client mode mean the GUI must talk to the core over a network API even on the same machine. Tauri is then a thin client, and the core is a separate daemon. The core could be the Tauri Rust process, but then it would stop with the GUI.
2. **Do not keep the database on the NAS.** SQLite (and most embedded databases) is unreliable over SMB/NFS because file locking there does not work properly, and concurrent access can corrupt the database. Documents can live on the NAS, while the index and sessions live on the host's local disk. If "databases on the NAS" is a real need, it means a client-server database or backups to the NAS, not a live database file on the share.
3. **On-request scanning fits the NAS well.** File change notifications over network shares are unreliable, so FR-4 (scan by mtime/size/hash) is the right approach, not just a simplification.
4. **The 8 GB of VRAM is shared.** The LLM, the embedding model and the reranker cannot all sit on the GPU at full context. Options: run embeddings and the reranker on CPU, unload the LLM during indexing, or reduce the context. `llama-server` can serve embeddings (`--embedding`) and reranking (`--reranking`) as separate instances, so the whole model layer can stay on llama.cpp. *Resolved in the spike:* LLM at 64k context and the reranker on the GPU, embeddings on the CPU, all in one `llama-server` ([ADR-0008](adr/0008-model-layer-and-agent-loop.md)).
5. **Multilingual models.** FR-9 limits the choice to multilingual embedding and reranking models (for example bge-m3 and bge-reranker-v2-m3) that are available in GGUF. Full-text search also needs stemming or tokenization for Russian, not only English.
6. **Scale is small enough for embedded storage.** 200–300k vectors of 1024 dimensions take about 1 GB in float32, so an embedded vector store (sqlite-vec, LanceDB) is enough. A separate vector database server is not needed.
7. **The agent needs a model with reliable tool calling** at the chosen quantization. This must be checked in the spike, together with multilingual answer quality. *Checked:* 427 of 427 valid tool calls; 58 of 60 answers judged correct and complete by the user, none wrong.
8. **README wording.** "No data leaves your machine" becomes "no data leaves the machines you control" once Host mode exists.
9. **Every request has a user identity.** Private sessions (FR-12) mean the core must know who sends each request, including local GUI and MCP clients. The local owner is a user too, not a special case without identity.
10. **Key-based authentication.** Pairing (DM-5) works like SSH `authorized_keys`: the host stores client public keys and revokes them by deleting the entry. A natural fit is mutual TLS with self-signed certificates, or a key-signed token over TLS. Either way the host also needs its own key, so clients can check that they connect to the right host.
11. **Cross-platform from day one.** C-4 rules out Windows-only libraries and paths, and means `llama-server` builds per OS (CUDA on Windows and Linux, Metal on macOS). CI should build and test on Windows and Linux at least.
12. **Scan detection must be cheap and deterministic.** FR-5 needs a rule such as "less than N characters of text per page on most pages". It has to be checked on real documents in the spike. *Checked:* fewer than 50 characters and images over at least half of the page ([ADR-0007](adr/0007-parsing-and-chunking.md)).
13. **The core API is an event stream, not request/response.** FR-15 and FR-16 mean the core sends typed events to the GUI (reasoning delta, answer delta, tool call, tool result, done or error), over SSE or WebSocket, also across the LAN. The same events are what the session stores. `llama-server` can return reasoning separately from the answer (`reasoning_content`), so the core does not have to parse it out of the text.

## 7. Open questions

- ~~**Q1.** Minimum RAM (QA-1): measure in the spike.~~ Resolved: 16 GB minimum, 32 GB recommended (spike S8).
- **Q2.** Answer quality targets (QA-7): set after the eval set exists. The experiments to run on it are listed in [ADR-0008](adr/0008-model-layer-and-agent-loop.md).
- ~~**Q3.** Who starts and stops `llama-server` in the product: the core (as a child process, with the model preset it generates) or the user (the core only connects). Decided with the project skeleton.~~ Resolved: the user starts it, the core connects ([ADR-0008](adr/0008-model-layer-and-agent-loop.md)); starting it from the core is FR-F6.
