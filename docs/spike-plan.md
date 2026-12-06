# Spike plan

Status: **done** (results in [spike-results.md](spike-results.md)).

The spike checks the riskiest assumptions in the [requirements](requirements.md) and the [ADRs](adr/) before the project skeleton is built. Each check has a question, a method, a pass criterion and a fallback. Results go into `docs/spike-results.md`, and ADRs or requirements are updated where a check fails or a number changes.

## Scope and rules

- **Timebox:** 4 working days. A check that does not fit is stopped, and its result is recorded as "not known" with what was learned.
- **Order:** by risk, so that a failure that changes the architecture shows up first.
- **Code:** throwaway scripts in `spike/`, run with `uv run`. They are not part of `just check` and are not reused as production code.
- **Platforms:** Windows 10 (development machine). Linux is checked later in CI (driver 11), not in the spike.
- **Documents:**
  - a **public sample set** (see [Sample documents](#sample-documents)), downloaded into `tmp/spike-docs/` (git-ignored) and never committed;
  - the user's **private documents** only through scripts that print counts, timings and errors, never the content (AGENTS.md). Output quality on private documents is judged by the user, not by the agent.
- **Dependencies:** everything listed in [Dependencies to install](#dependencies-to-install) is installed only after the user approves it.

## Checks

### S1. Python 3.14 environment

- **Question:** do all key dependencies install and import on Python 3.14?
- **Why:** [ADR-0002](adr/0002-python-tooling.md), [ADR-0003](adr/0003-storage.md), [ADR-0007](adr/0007-parsing-and-chunking.md).
- **Method:** a `pyproject.toml` in `spike/` with `fastapi`, `uvicorn`, `sse-starlette`, `pydantic`, `cryptography`, `mcp`, `lancedb`, `pyarrow`, `PyStemmer`, `pypdfium2`, `markdown-it-py`, `mdit-py-plugins`, `docling` (PyTorch CPU build), `psutil`; `uv sync`, then import each package and run one trivial call.
- **Pass:** all install from wheels (no local compilation) and import on Windows. Linux is confirmed when CI is set up.
- **Fallback:** Python 3.13 for the whole project (ADR-0002).

### S2. LLM: tool calling and answer quality

- **Question:** does the chosen ~9B model at the chosen quantization call tools reliably and answer well in English and Russian?
- **Why:** driver 7, FR-11, FR-15, QA-3.
- **Method:**
  - Model: `Qwen3.5-9B-DeepSeek-V4-Flash-MTP-Q4_K_M.gguf`, with the user's current `llama-server` settings as the baseline (flash attention, KV cache `q4_0`, 120k context, one slot, `reasoning-format = deepseek`, `temp 1.0`, `top-p 0.95`, `top-k 64`).
  - For the spike, `llama-server` listens on `127.0.0.1` and runs **without** its own agent mode and MCP servers (`--agent`, `--mcp-servers-config`): in this project the core runs the agent loop and executes the tools (FR-11, ADR-0004), so `llama-server` only receives tool definitions and returns tool calls. Whether its agent mode gets in the way of that is checked first.
  - A script runs an agent loop with mock tools that match FR-11 (`search`, `read_fragment`, `read_neighbours`, `list_documents`, filters) over a fixed set of 20 tasks: 10 in English, 10 in Russian, some needing 2–4 steps, some needing a cross-language answer.
  - Measure: time to first token, tokens per second, VRAM at 32k and at the largest context that fits.
  - If tool calls or long-context answers are poor, repeat with the KV cache at `q8_0` to see whether the `q4_0` cache is the cause.
  - Two parallel requests (Host mode with several users): with one slot the second request waits; with two slots each gets half the context. Record both, to choose the slot count.
- **Pass:**
  - ≥ 95 % of tool calls are valid (parseable, correct schema);
  - ≥ 85 % of tasks call the right tools with sensible arguments and reach a correct answer, as judged by the user;
  - the answer is in the language of the question and cites what the tools returned;
  - first token ≤ 5 s on a simple question (QA-3);
  - reasoning and answer arrive as separate streams.
- **Fallback:** another model or quantization of the same size; a smaller context; fewer agent steps with a fixed retrieve-then-answer flow for simple questions.

### S3. Embeddings and reranker on `llama-server`

- **Question:** do bge-m3 and bge-reranker-v2-m3 work in GGUF on `llama-server`, fast enough and next to the LLM in 8 GB VRAM?
- **Why:** drivers 4 and 5, FR-8, FR-9, QA-5.
- **Method:**
  - `llama-server --embedding` with bge-m3 and `llama-server --reranking` with bge-reranker-v2-m3, each on CPU and on GPU, with and without the LLM loaded.
  - Check whether one `llama-server` with a models preset (as the user already runs it) can serve the LLM, the embedding model and the reranker together, or whether they need separate instances.
  - Embedding throughput (chunks of ~400 tokens per second) and reranking time for 50 candidates.
  - Cross-lingual sanity check: 10 Russian queries over English passages and 10 the other way round.
  - Compare the embeddings with a reference implementation on a few texts (cosine similarity close to 1), to catch a broken GGUF conversion.
- **Pass:**
  - embeddings and reranker fit next to the LLM (on GPU or on CPU);
  - embedding throughput on the chosen device allows ~300k chunks overnight (≥ 10 chunks/s);
  - reranking 50 candidates ≤ 1 s;
  - the right passage is in the top 5 for ≥ 8 of 10 cross-lingual queries in each direction.
- **Fallback:** embeddings on CPU during the day and on GPU in an exclusive indexing run (FR-F5); smaller reranker candidate list; another multilingual model in GGUF.

### S4. LanceDB retrieval at the design point

- **Question:** is hybrid retrieval fast enough at ~300k chunks, and does full-text search work on the pre-stemmed column?
- **Why:** [ADR-0003](adr/0003-storage.md), QA-2, QA-4.
- **Method:**
  - A table with 300k rows: text, pre-stemmed text (PyStemmer, by alphabet), 1024-dimension vectors (real embeddings for a sample, random for the rest), location and date columns.
  - Full-text index on the stemmed column with stemming and stop words off; vector search without and with an ANN index; filters by location and date.
  - Measure p50 and p95 latency of: BM25 alone, vector alone, both plus fusion; time of `optimize()` after adding 1k rows; size on disk.
  - Check that a Russian word form in the query finds other forms in the text (stemming works end to end).
- **Pass:** BM25 + vector + fusion p95 < 1 s without reranking (QA-4); stemming finds word forms in both languages.
- **Fallback:** ANN index earlier; int8 or smaller vectors; fewer candidates per search.
- **Also records:** the row count at which an ANN index starts to pay off.

### S5. PDF parsing: Docling and pypdfium2

- **Question:** how much better is Docling on manuals with tables and columns, how slow is it on CPU, and how much memory does it need?
- **Why:** [ADR-0007](adr/0007-parsing-and-chunking.md), FR-19, QA-5, C-3.
- **Method:**
  - Download the Docling models once into a local directory and run with `artifacts_path`, OCR off, and network access blocked for the process (for example `HF_HUB_OFFLINE=1` plus a check that no connection is made).
  - On ~10 public sample documents: parse with both parsers, save the output as Markdown side by side for the user to compare (tables, reading order, headings).
  - On public and private documents: seconds per page, seconds per table, peak memory per worker process, failures.
  - Record the licenses of the model files that were downloaded.
- **Pass:**
  - the user judges Docling's tables and reading order clearly better on most of the sample;
  - no network access at run time;
  - model licenses are compatible with MIT distribution;
  - speed and memory are recorded, and QA-5 is updated from them.
- **Fallback:** `fast` as the default and `layout` by override (FR-19 already allows it); Docling with its table model off.

### S6. Scan, header and footer rules

- **Question:** what simple rules detect scanned PDFs (FR-5) and repeated page headers and footers?
- **Why:** driver 12, [ADR-0007](adr/0007-parsing-and-chunking.md).
- **Method:** a script over public and private PDFs that prints, per file, only numbers: pages, characters per page (min, median), share of pages under a threshold, number of lines repeated on most pages. The user labels which files are scans.
- **Pass:** one rule (for example "fewer than N characters on more than X % of pages") classifies every labelled file correctly; a header and footer rule removes repeated lines without removing body text on the sample.
- **Fallback:** a stricter rule plus an indexing note "possibly a scan" for borderline files.

### S7. Characters per token

- **Question:** what characters-per-token ratio keeps chunks at or under 400 tokens?
- **Why:** [ADR-0007](adr/0007-parsing-and-chunking.md).
- **Method:** tokenize sample English and Russian text with the bge-m3 tokenizer (through the `llama-server` tokenize endpoint) and compute the ratio per language.
- **Pass:** a ratio per language (or one conservative ratio) such that ≥ 95 % of chunks are ≤ 400 tokens.
- **Fallback:** count real tokens through `llama-server` during chunking.

### S8. Memory (Q1)

- **Question:** how much RAM does a host need?
- **Why:** QA-1, Q1.
- **Method:** peak RAM of the whole system while the LLM answers and indexing runs with Docling workers (from S2, S3, S5), with 1, 2 and 4 workers.
- **Pass:** a recorded minimum RAM and a default worker count for it; QA-1 is updated.

### S9. Tauri network client

- **Question:** can the Tauri Rust side connect to a self-signed TLS endpoint with a pinned fingerprint and pass an SSE stream to the frontend?
- **Why:** [ADR-0004](adr/0004-api-and-event-transport.md), [ADR-0005](adr/0005-authentication.md). The developer does not know Rust, so the risk is effort, not feasibility.
- **Method:** a minimal FastAPI + uvicorn server with a self-signed certificate and an SSE endpoint; a minimal Tauri app whose Rust command connects with a pinned certificate and forwards events over a Tauri channel to a page that prints them. A wrong certificate must be rejected.
- **Pass:** events arrive in order; a wrong certificate is rejected; the Rust code is small enough for the developer to review (rough size recorded).
- **Fallback:** keep the design, but budget more time for the Rust client in the roadmap.

## Not in the spike

- The eval set and answer quality targets (QA-7, Q2): built after the skeleton, in the roadmap's evals step.
- The MCP stdio proxy, authentication flows and pairing: standard pieces, built during implementation.

## Dependencies to install

Need the user's approval before installation:

- **uv** (system tool, ADR-0002).
- **Python packages** for S1 (listed there), installed into `spike/` only.
- **Models:** bge-m3 and bge-reranker-v2-m3 in GGUF, Docling models. The LLM and `llama-server` are already installed.
- **For S9:** Rust toolchain (rustup), Tauri prerequisites for Windows, Node.js.

## Sample documents

Public candidates, chosen to cover what the checks need. Each one is checked when it is downloaded (link works, text layer present or not as expected); the user can drop or replace any of them.

| Need | Candidates | Used in |
|---|---|---|
| English, multi-column with tables | IRS "Instructions for Form 1040" (three columns, many tables; US public domain); BERT paper, arXiv 1810.04805 (two columns, tables) | S5, S6 |
| English, large specification with tables | Raspberry Pi RP2040 datasheet (~600 pages, register tables); NIST SP 800-63B (tables; US public domain) | S5, S6, S8 |
| Russian, tables | Rosstat "Россия в цифрах" (statistical tables); Bank of Russia annual report | S5, S6 |
| Russian, manuals | A user manual of a household appliance with a Russian section, from the manufacturer's site (multi-column, tables, often several languages in one file) | S5, S6 |
| Scans (no text layer) | A scanned public-domain book from the Internet Archive; an old GOST standard published as a scan | S6 |
| Same text in English and Russian | UN documents published in both languages (for example a UN report with tables); MDN Web Docs pages in English and Russian (Markdown sources, CC BY-SA) | S3, S7 |
| Markdown | MDN Web Docs Markdown sources (`mdn/content`, `mdn/translated-content` for Russian); "The Rust Programming Language" book sources (MIT/Apache) | S4, S7 |

S4 needs ~300k chunks: real chunks from the sample are used where they exist, and the rest of the table is filled with generated rows.
