# Spike results

Results of the checks in the [spike plan](spike-plan.md). Each section names the check, the result, the numbers and what changes in the ADRs or requirements.

## Summary

No check changes the architecture in the ADRs. The model layer, the storage and the parsing work as planned, with the settings and limits below.

| # | Check | Result | Key numbers |
|---|---|---|---|
| S1 | Python 3.14 environment | ✅ | All dependencies install from wheels on Windows |
| S2 | LLM tool calling and answers | ✅ | 427/427 valid tool calls; with the core's agent rules (v2) the user judged 58/60 answers correct and complete, 0 wrong (2 add advice not in the sources); first visible token 0.1–0.7 s; ~51 tokens/s |
| S3 | Embeddings and reranker | ✅ with the reranker on the GPU | Embeddings on CPU 13 chunks/s; reranking 20 candidates 0.6 s on GPU (3.5 s on CPU); cross-lingual top-1 10/10 both ways |
| S4 | LanceDB at 300k chunks | ✅ | Hybrid search 4–5 ms with IVF_HNSW_SQ, ~0.75 s without an ANN index; stemming finds word forms 8/8 |
| S5 | Docling vs pypdfium2 | ✅ | User: Docling better on 9/9 documents, worse on none; tables rebuilt, headings found, no lost characters; 1.9 s/page on average (0.7–6 s); ~2 GB per worker; offline |
| S6 | Scan and header/footer rules | ✅ | One rule classifies all labelled files, including a mixed file |
| S7 | Characters per token | ✅ use real token counts | ~4 characters per token for prose (EN and RU), down to 1.7 for technical tables |
| S8 | Memory next to the chat | ✅ | Minimum 16 GB RAM, 32 GB recommended; indexing slows the chat and embeddings (shared CPU) |
| S9 | Tauri network client | ✅ | Pinned TLS + SSE to the frontend in 127 lines of Rust; a wrong certificate is rejected |

### What changes

- **Model layer:** one `llama-server` with a models preset: LLM on the GPU with 64k context and two slots, reranker on the GPU, embeddings on the CPU; no reasoning budget; a token limit per request against loops; prompt cache 2–4 GB.
- **Agent loop:** explicit answer language, forced final answer on the last step, step limit, compact tool results; sources for citations come from the fragments the agent read.
- **GUI:** streamed reasoning with a timer, stop, retry and continue (new requirement).
- **Storage (ADR-0003):** IVF_HNSW_SQ vector index above ~40k rows; `optimize()` with cleanup of old versions.
- **API (ADR-0004):** FastAPI's built-in SSE.
- **Parsing (ADR-0007):** long-lived Docling workers (2 by default), lower OS priority than the chat, scan and header/footer rules, chunk sizes in real tokens, `fast` detects lost characters.
- **Requirements:** QA-1 (RAM, 64k context), QA-3 (first visible token), QA-5 (indexing takes days on CPU for the design point; the GPU in an exclusive run, FR-F5, is the real speed-up), Q1 closed.

### Open

- The eval set (QA-7): recall on real documents and the experiments listed in [ADR-0008](adr/0008-model-layer-and-agent-loop.md).

## S1. Python 3.14 environment

- **Date:** 2026-12-01
- **Result:** **passed**
- **Environment:** Windows 10 (10.0.19045), Python 3.14.3 (system install), uv 0.13.10.
- **Method:** [`spike/pyproject.toml`](../spike/pyproject.toml) with `no-build = true`, so any package without a wheel would fail the install; [`spike/s1_imports.py`](../spike/s1_imports.py) imports each package and makes one trivial call.

| Package | Version | Check |
|---|---|---|
| fastapi | 0.165.0 | Request through the test client |
| uvicorn | 0.55.0 | Config created |
| sse-starlette | 3.7.1 | Imported (not needed, see below) |
| pydantic | 2.14.4 | Model serialized |
| cryptography | 50.0.2 | Ed25519 sign and verify |
| mcp | 2.3.0 | Server object created |
| lancedb | 0.42.1 | Table created and counted |
| pyarrow | 26.0.1 | Table created |
| PyStemmer | 3.1.0 | `документами` → `документ`, `documents` → `document` |
| pypdfium2 | 5.15.2 | PDF with one page created |
| markdown-it-py | 4.3.0 | Parsed with the front matter plugin |
| docling | 2.155.0 | Imported (parsing is checked in S5) |
| torch | 2.15.0 | CPU build (`cuda=False`), tensor sum |
| psutil | 7.2.2 | Process memory read |

### Findings

- **All packages install from wheels on Python 3.14.** No fallback to 3.13 is needed on Windows. Linux is confirmed in CI.
- **FastAPI has built-in SSE** (`fastapi.sse`, `EventSourceResponse`), so `sse-starlette` is not needed (ADR-0004 allowed either).
- **MCP SDK 2.x renamed `FastMCP` to `MCPServer`** and changed other APIs. Examples written for 1.x do not work. Mounting the Streamable HTTP endpoint into FastAPI (ADR-0004) is checked with the 2.x API during implementation.
- **The environment takes about 1.5 GB** (131 packages), mostly PyTorch, torchvision and transformers pulled in by Docling. This is the install size users get from ADR-0007.
- **PyTorch from PyPI is CPU-only on Windows**, which is what ADR-0007 wants. On Linux, PyPI's PyTorch wheels include CUDA and are several times bigger; the Linux install (and CI) should take PyTorch from the CPU-only index.

### Changes

- ADR-0004: use FastAPI's built-in SSE; drop `sse-starlette`. To be applied with the other ADR updates after the spike.

## S2. LLM: tool calling and answer quality

- **Date:** 2026-12-01
- **Result:** **passed.** Tool calling works, also at long context and with two users; the user judged 58 of 60 answers correct and complete (97 %), none wrong. Long reasoning is accepted and shown as it is; a server-level reasoning budget was tried and dropped (see Decisions).
- **Environment:** RTX 2070 Super (8 GB), `llama-server` b11827 in router mode with a models preset, model `Qwen3.5-9B-DeepSeek-V4-Flash-MTP` (Q4_K_M), the user's settings (KV cache `q4_0`, 120k context, one slot, `temp 1.0`, `top-p 0.95`, `top-k 64`, `reasoning-format deepseek`). The preset has `agent = true` for this model.
- **Method:** [`spike/s2_agent.py`](../spike/s2_agent.py) runs an agent loop (up to 8 steps) with mock tools from FR-11 (`search`, `read_fragment`, `read_neighbours`, `list_documents`) over a small made-up corpus ([`spike/s2_corpus.py`](../spike/s2_corpus.py)): 8 documents, 15 fragments, English and Russian, one table. 20 tasks (10 English, 10 Russian, including multi-step, cross-language and "collect all cases" questions), 3 runs each, in two variants:
  - **baseline:** a plain system prompt;
  - **v2:** the core states the answer language explicitly, forces a final answer without tools on the last step, and parses citations tolerantly (Cyrillic look-alike letters in ids).
- **Transcripts:** `tmp/s2/<label>/`; the baseline and v2 answers for review in `tmp/s2/review.md` (not committed).

| Metric (60 runs each) | Baseline | v2 |
|---|---|---|
| Valid tool calls | **207/207** | **220/220** |
| Needed fragments seen in tool results | 60 | 60 |
| Answer in the language of the question | 55 | **60** |
| Expected content in the answer | 55 | **60** |
| Needed fragment cited | 48 | 45 |
| No answer within 8 steps | 3 | **0** |
| Median time per task | 7.6 s | 8.3 s |
| Median prompt processing, first step | 0.11 s | 0.10 s |
| Median generation speed | 52 tokens/s | 52 tokens/s |

The citation counts include 6 runs of the two "list documents" tasks, where there is no fragment to cite; the answers there are correct.

### Findings

- **`--agent` does not get in the way.** With tools in the request, `llama-server` returns the tool calls to the client and executes nothing itself.
- **Tool calling is reliable:** 427 of 427 calls valid, with sensible arguments (search queries in the right language, filters by folder and date). Driver 7 holds for this model.
- **Reasoning and answer arrive separately** (`reasoning_content` and `content`, also when streaming), as FR-15 needs.
- **The agent loop needs three things from the core** (all in v2, which removed every language error and every endless loop):
  - **state the answer language explicitly.** Without it the model sometimes answers in the language of the documents (5 of 60);
  - **force a final answer on the last step** (`tool_choice: none` plus an instruction). Without it, open questions ("collect all cases") loop until the step limit, although the needed fragments were found in the first steps;
  - **a step limit;** 8 is enough for these tasks.
- **Inline citations written by the model are not reliable.** In v2, about 6 of 54 answers that should cite have no citation or only `[1]`, and about 3 use other formats (`[Cite D5-2]`, `[Id: D7-1]`, `[D2-1, D2-2]`); the model also writes ids with Cyrillic letters (`[Д3-2]`). So FR-10 cannot rely on the model's text alone: the core should attach as sources the fragments that the agent actually read (it knows them from the tool results), and use the inline markers, parsed tolerantly, only to point at fragments in the text.
- **Reasoning length is not controlled and can be long.** On a trivial question without tools, reasoning took 160–2,500 tokens (about 3–50 s before the first answer token; 18–22 s in the streamed checks). None of these changed it: `chat_template_kwargs` (`enable_thinking`, `thinking`), `reasoning_budget`, `reasoning_effort`, `thinking_budget_tokens` in the request, or a system prompt asking for short reasoning (that made it longer). In the agent tasks reasoning was shorter, and a whole task took 8 s (median).
- **QA-3** (first token within 5 s): the first reasoning token arrives in 0.1–0.7 s, and the GUI shows reasoning (FR-15), so the target is met if it counts the first visible token. The first *answer* token has no bound.
- **VRAM:** with this model at 120k context, the GPU has 7.6 of 8 GB in use (including the desktop). The KV cache for the whole context is allocated at start, so VRAM does not grow with the actual context. There is no room left for the embedding model or the reranker on the GPU (affects S3).

### Long context

6 tasks × 2 runs (v2), with unrelated fragments added in front of the first search result, so the needed fragments come after them.

| Context of the first step | Answers correct | Valid tool calls | Prompt processing | Median time per task |
|---|---|---|---|---|
| ~30k tokens | 12/12 | 37/37 | ~25 s (~1,250 tokens/s) | 42 s |
| ~84k tokens | 11/12 | 44/44 | ~89 s (~940 tokens/s) | 116 s |

- **Quality holds at long context** with the `q4_0` KV cache, so the `q8_0` comparison is not needed.
- **Context size costs time, not quality.** Every new 30k tokens in a step cost ~25 s of prompt processing; later steps reuse the prompt cache and are fast. For interactive answers the core has to keep tool results small (a few short fragments per call, not whole documents) and keep a context budget per turn.

### Two users at once (one slot)

[`spike/s2_parallel.py`](../spike/s2_parallel.py): three pairs of tasks, first one after another, then at the same time.

| Pair | One after another (each, total) | At the same time (each, total) |
|---|---|---|
| en-07 + ru-01 | 9.2 + 8.5 = 17.7 s | 31.7 / 13.4 s, total 31.7 s |
| en-03 + ru-05 | 24.5 + 22.1 = 46.6 s | 41.5 / 55.9 s, total 55.9 s |
| en-05 + ru-07 | 6.0 + 6.3 = 12.3 s | 11.4 / 14.3 s, total 14.4 s |

- All answers stay correct. Agent steps are separate requests, so the two turns take turns step by step; each user waits about 1.5–3.5 times longer than alone, and the total is longer than running them one after another, probably because the single slot switches between the two conversations and loses its prompt cache.

### Reasoning budget and two slots

The preset was changed to `reasoning-budget = 512` and `parallel = 2` (120k context shared by two slots, 60k each; VRAM unchanged).

**Reasoning budget, questions without tools** (14 runs of the same two trivial questions):

- The reasoning is cut at about 512 tokens (~2,100 characters). Time to the answer: median ~16 s, down from ~18–22 s; minimum 4 s, maximum ~50 s.
- **In about 3 of 14 runs the cut leaks:** the model keeps reasoning in the answer text, writes `</think>` itself, and gives the real answer after it (one answer was 9,100 characters, the real answer at the end).

**Reasoning budget, agent tasks** (v2, 20 tasks × 3, label `v2-budget512`):

| Metric (60 runs) | v2 | v2 + budget 512 |
|---|---|---|
| Valid tool calls | 220/220 | 205/205 |
| Answer in the language of the question | 60 | 60 |
| Expected content in the answer | 60 | 59 |
| Needed fragment cited | 45 | 50 |
| No answer within 8 steps | 0 | 0 |
| Median time per task | 8.3 s | 7.6 s |
| Reasoning per step: median / max characters | 222 / 2,003 | 242 / 1,741 |
| Answers with leaked reasoning | 0 | 0 |
| Streamed trivial question: first answer token | 22 s | 9.9 s |

- In agent steps the reasoning is short, so the budget almost never cuts it, and the quality is the same. The budget limits the worst case for questions the model answers without tools.

**Two slots** (same pairs as above):

| Pair | One after another (each, total) | At the same time (each, total) |
|---|---|---|
| en-07 + ru-01 | 8.8 + 9.1 = 17.9 s | 14.5 / 11.8 s, total 14.5 s |
| en-03 + ru-05 | 20.7 + 14.6 = 35.3 s | 13.6 / 29.1 s, total 29.1 s |
| en-05 + ru-07 | 3.1 + 5.0 = 8.1 s | 5.9 / 7.3 s, total 7.3 s |

- With two slots both users progress at once: each waits about 1.3–2 times longer than alone (1.5–3.5 with one slot), and the total is shorter than one after another. All answers stay correct. The cost is 60k context per request, which is enough given the context budget above.

### Recommendations

### Decisions

Decided with the user after the measurements (2026-12-02):

- **No reasoning budget.** When the budget is reached, `llama-server` closes the reasoning block and the model keeps reasoning in the answer text. The user saw the same in a manual test: four minutes of reasoning arrived as the "answer" while reformatting a code fragment. A long but honest reasoning is better than reasoning shown as an answer, which looks like a bug or like hiding something. Without the budget, no reasoning leaked into answers in 120 runs (baseline and v2), so the core needs no step that moves text around.
- **QA-3 counts the first visible token**, reasoning or answer (FR-15 streams the reasoning): 0.1–0.7 s, met. The time to the first answer token is tracked in the evals, not as a requirement.
- **Long reasoning is handled in the open:**
  - the GUI shows the reasoning as it streams, collapsed, with a running timer ("Thinking… 35 s");
  - the user can stop the turn at any time (FR-17);
  - prompts and tool descriptions are made as precise as possible (clear criteria for when to stop searching), and the effect is measured on the eval set. Asking the model directly for short reasoning made it longer in S2, so the lever is a clearer task, not an instruction about reasoning.
- **Endless loops are a separate problem.** The model rarely gets stuck repeating itself (seen by the user in the `llama-server` web UI; stopping and asking "try again" or "continue", or regenerating the same question, usually helped, but not always). So:
  - a limit on generated tokens per request (`max_tokens`, around 4–8k) as a guard against loops, not against long reasoning; a turn that hits it ends with a visible "stopped: the answer was too long" event, like a stop by the user;
  - the user can **retry** a turn (run the same question again) and **continue** a stopped turn; this is a new requirement next to FR-17;
  - repetition detection in the stream and sampler settings against repetition (for example llama.cpp's DRY sampler or a presence penalty) can be tried on the eval set later.
- **Reasoning language:** the model reasons in English also for Russian questions. Users see it in the collapsed block; whether to ask for reasoning in the question's language is checked on the eval set, because it may change quality.

### Recommendations

- **`llama-server`:** `parallel = 2`, no `reasoning-budget`, `max_tokens` per request set by the core.
- **Agent loop:** explicit answer language, forced final answer on the last step, step limit 8, compact tool results and a context budget per turn, a token limit per request against loops.
- **Citations (FR-10):** sources come from the fragments the agent read; inline markers are parsed tolerantly.
- **GUI:** streamed reasoning with a timer, stop (FR-17), retry and continue.

### User's review of the answers

- **Date:** 2026-12-02. The user marked all 60 answers of the v2 run (no reasoning budget) against the source fragments in `tmp/s2/review-v2.md`: `ok` (correct and complete, nothing made up), `partial` (incomplete, or adds something not in the sources), `wrong` (factual error or misleading). Citation format was not judged.

| Mark | All | English | Russian |
|---|---|---|---|
| `ok` | **58 (97 %)** | 28 | 30 |
| `partial` | 2 | 2 | 0 |
| `wrong` | **0** | 0 | 0 |

- **Passed:** 97 % of answers are correct and complete (criterion ≥ 85 %), with no factual errors.
- **Both `partial` answers and one borderline `ok` are the same task** (en-06, "the red light on my heater is blinking"): in all three runs the model adds sensible safety advice (for example "place the heater in an open, well-ventilated area") that is not in the source. On "what should I do" questions it pulls in general knowledge.
- **Fix to try on the eval set:** a prompt rule "answer only from the sources; if you add general knowledge, mark it clearly as such". No answer was incomplete.

## S3. Embeddings and reranker on `llama-server`

- **Date:** 2026-12-02
- **Result:** **passed with the reranker on the GPU.** Embeddings on the CPU and cross-lingual retrieval passed at once; reranking on the CPU failed the latency target, and moving the reranker to the GPU (with a smaller LLM context) fixed it.
- **Models:** `bge-m3-q8_0.gguf` from `ggml-org/bge-m3-Q8_0-GGUF` (SHA-256 `aa473d51…a173`) and `bge-reranker-v2-m3-Q8_0.gguf` from `gpustack/bge-reranker-v2-m3-GGUF` (SHA-256 `a43c7c9b…a1d3`), both checked against the hashes on Hugging Face; stored in `tmp/models/` (not committed).
- **Setup:** both models added to the user's models preset next to the LLM: CPU only (`ngl = 0`), 8k context, batch and micro-batch 2,048, loaded on the first request. The LLM stays loaded on the GPU (`parallel = 2`; `reasoning-budget = 512` was still set during S3–S8, which does not affect these measurements).
- **Method:** [`spike/s3_embeddings.py`](../spike/s3_embeddings.py) with passages and queries from [`spike/s3_passages.py`](../spike/s3_passages.py): pseudo-chunks of 1,600 characters (~383 tokens) mixed from English and Russian sentences; 10 Russian queries over English passages and 10 English queries over Russian passages, in a pool of 46 texts (the 20 passages, the 15 S2 fragments and 8 filler sentences).

| Metric | Result | Pass criterion |
|---|---|---|
| One `llama-server` serves the LLM, embeddings and reranker | Yes, models load on the first request (2.4 s and 1.7 s) | — |
| Embedding vector | 1,024 dimensions, normalized | — |
| Embedding throughput on CPU, ~400-token chunks | 8.1 chunks/s (batch 1), 12.1 (batch 8), **13.0 (batch 32)** | ≥ 10 chunks/s ✅ |
| Reranking 50 candidates of ~400 tokens on CPU | **8.2–8.3 s** | ≤ 1 s ❌ |
| Reranking, other sizes (CPU) | 10 × 400 tokens: 1.7–2.2 s; 20 × 400: 3.5 s; 10 × 150: 1.1 s; 50 × 150: 4.8 s | — |
| Cross-lingual, Russian query → English passage | top-1 **10/10** (vector), 10/10 after reranking | top-5 ≥ 8/10 ✅ |
| Cross-lingual, English query → Russian passage | top-1 **10/10** (vector), 10/10 after reranking | top-5 ≥ 8/10 ✅ |
| Cosine: translation pair / unrelated sentence | 0.935 / 0.339 | — |
| Memory (RSS) | bge-m3 ~0.9 GB, reranker ~0.9 GB, LLM process ~5.4 GB, router ~0.2 GB | — |

### Findings

- **The whole model layer fits in one `llama-server`** with a models preset; the core needs one address and picks the model per request.
- **Embeddings on CPU are fast enough for the design point:** ~300k chunks at 13 chunks/s take about 6.5 hours, which fits "overnight" (QA-5). Batches of 8–32 chunks per request are needed; one chunk per request is ~40 % slower.
- **Reranking on CPU is too slow for 50 candidates:** about 0.17 s per ~400-token candidate. QA-4 excludes reranking, but every agent search call would wait for it.
- **Cross-lingual retrieval works** in both directions, already with the vectors alone. The test is easy (distinct topics, small pool); harder cases come with the real documents and the eval set.
- **The GGUF conversion looks sound:** a translation pair has cosine 0.935, an unrelated sentence 0.339, and retrieval is correct. The comparison with the reference PyTorch model (another ~2.2 GB download) was skipped, because these checks would already catch a broken conversion.
- **Characters per token:** a mixed English and Russian chunk of 1,600 characters is 383 bge-m3 tokens (~4.2 characters per token); per-language ratios are measured in S7.

### Options for reranking

1. **Rerank fewer candidates:** 10–20 instead of 50 (1.7–3.6 s on CPU), after fusing BM25 and vector results.
2. **Reranker on the GPU:** needs VRAM, so the LLM context must shrink (now 120k, 7.6 of 8 GB in use).
3. **Shorter candidates for reranking:** rerank on the first ~150 tokens of a chunk (10 candidates in 1.1 s), at some cost in accuracy.
4. **No reranker:** fusion only (FR-8 lists reranking, so this changes a requirement).

### Reranker on the GPU (option 2, measured)

The preset was changed: LLM context 65,536 (two slots of ~32k), reranker `ngl = 99`. The embedding model stays on the CPU.

| Metric | Result |
|---|---|
| VRAM: LLM alone / LLM + reranker | 6.7 / 7.3 of 8 GB |
| Reranker load on the first request | 7.7 s |
| Reranking ~400-token candidates: 10 / 20 / 50 | **0.29–0.31 / 0.57–0.61 / 1.45–1.80 s** (CPU: 1.7–2.2 / 3.5–3.6 / 8.2–8.3 s) |
| Reranking 50 candidates of ~150 tokens | 0.73–0.76 s |
| LLM generation, reranker loaded vs unloaded (18 requests each, alternating) | 51.2 vs 51.1 tokens/s |
| Agent tasks (v2, 20 tasks, reranker loaded) | 20/20 language, 20/20 expected content, 63/63 valid tool calls, 50.6 tokens/s, 8.9 s per task |

- The reranker on the GPU is about 5 times faster than on the CPU and does not slow the LLM. One agent run right after the restart showed 33 tokens/s; the alternating comparison and a repeated run did not reproduce it.
- 20 candidates are reranked in ~0.6 s, within the 1 s target; 50 candidates take 1.5–1.8 s.

### Recommendations

- **Model layer:** one `llama-server` with a models preset: the LLM on the GPU with 64k context and two slots (~32k per request, enough for the context budget from S2), the reranker on the GPU, the embedding model on the CPU (fast enough for indexing; the GPU can take it in the exclusive indexing mode, FR-F5).
- **Hybrid search:** fuse BM25 and vector results, rerank the top **20** (~0.6 s), give the agent a few of the best. The number is a setting; the eval set (QA-7) will show whether 20 is enough.
- **Embedding requests:** batches of 8–32 chunks.
- QA-1 changes: the 128k context in QA-1 becomes 64k shared by two slots, to leave VRAM for the reranker.

## S4. LanceDB retrieval at the design point

- **Date:** 2026-12-02
- **Result:** **passed.** Hybrid retrieval takes 4–8 ms with an ANN index (p95 ≤ 9 ms) and ~0.75 s without one; stemming finds other word forms in both languages.
- **Method:** [`spike/s4_lancedb.py`](../spike/s4_lancedb.py), LanceDB 0.42.1, database in `tmp/s4/db` (not committed). One table of **300,000 rows**: text (~1,600 characters), pre-stemmed text, 1,024-dimension vector, folder, date.
  - 2,035 rows have real bge-m3 embeddings: the 20 passages from S3, the 15 fragments from S2, and 2,000 chunks made of real sentences.
  - The other rows have random unit vectors and text generated from 50,000 made-up words (Latin and Cyrillic, Zipf-like frequencies), so they never match the real passages.
  - 40 real queries (the S3 queries and the S2 task questions), embedded with bge-m3.
  - Full-text index on the stemmed column with the whitespace tokenizer, no lower-casing, stemming, stop words or ASCII folding by LanceDB (ADR-0003).

| Step | Time |
|---|---|
| Embedding 2,035 real rows (CPU) | 131 s |
| Writing 298k generated rows | 42 s |
| Compaction | 16 s |
| Full-text index | 4 s |
| IVF_PQ index / IVF_HNSW_SQ index | 26 s / 102 s |
| Adding 1,000 rows / `optimize()` after it | < 0.1 s / 1.8 s |

| Query (40 queries, top-50) | p50 | p95 | Recall@10 vs exact |
|---|---|---|---|
| BM25 | 1.7 ms | 2.6 ms | — |
| Vector, no ANN index (exact) | 741 ms | 824 ms | 1.00 |
| Vector, no ANN, folder filter / date filter | 784 / 815 ms | 795 / 824 ms | — |
| **Hybrid (BM25 + vector + RRF → top-20), no ANN** | **739 ms** | **769 ms** | — |
| Vector, IVF_PQ, defaults | 6.9 ms | 26.9 ms | **0.34** |
| Vector, IVF_PQ, `nprobes 40`, `refine_factor 5` | 10.6 ms | 12.0 ms | 0.94 |
| Hybrid with IVF_PQ | 8.1 ms | 8.9 ms | — |
| Vector, IVF_HNSW_SQ, defaults | 2.9 ms | 236.9 ms (one cold query) | **0.96** |
| **Hybrid with IVF_HNSW_SQ** | **4.2 ms** | **5.0 ms** | — |

Stemming: 8 of 8 queries with other word forms found their passage at rank 1 (`пароли рабочей почты` → "Пароль к рабочей почте", `зимней шиной` → "Зимние шины", `варенью`, `огурцов`, `командировочного расхода`; `renewing passports`, `descaling dishwashers`, `invoice payments`).

### Findings

- **QA-4 is met even without an ANN index** (hybrid p95 769 ms at 300k rows), but with little margin. Exact vector search grows linearly: about 2.5 µs per row, so ~100 ms at ~40k rows.
- **IVF_HNSW_SQ is the better index here:** recall 0.96 with default settings and the fastest queries. Building it takes ~100 s at 300k rows, once per indexing run.
- **IVF_PQ with default settings loses recall** (0.34 at 1,024 dimensions); it needs `nprobes` and `refine_factor` to reach 0.94. Not worth it next to HNSW.
- **Recall here is optimistic:** the real rows stand out from random vectors. The eval set (QA-7) checks recall on real data.
- **Stemming in the core works end to end** with LanceDB's full-text index on the pre-stemmed column.
- **New rows are found before `optimize()`**, so search works during an indexing run; `optimize()` is fast after small additions.
- **Filters by folder and date** cost nothing extra.
- **Size on disk: 3.5 GB** for 300k rows. The vectors are ~1.2 GB; the rest is two text columns (Cyrillic takes two bytes per character), indexes and old versions. `optimize()` keeps old versions for 7 days by default, so the core must pass `cleanup_older_than` to free space.
- **API changes in LanceDB 0.42:** `create_fts_index()` and `create_index(metric=…)` are deprecated in favour of `create_index(column, config=FTS(…))` and `config=IvfHnswSq(…)`; `table_names()` is replaced by `list_tables()`; search results will stop including `_score` and `_distance` unless asked for. Use the new API in the implementation.

### Changes (S4)

- ADR-0003: the vector index is IVF_HNSW_SQ, created (or updated by `optimize()`) at the end of an indexing run once the table has more than ~40k rows; below that, exact search is fast enough. `optimize()` runs with `cleanup_older_than`. The text column stores only what citations need; whether the original text is kept twice (original and stemmed) is decided in the implementation.

### Changes

- Agent design (implementation): explicit answer language, forced final answer, step limit, sources from the fragments the agent read, tolerant parsing of inline citations. To be recorded with the other updates after the spike.

## S5. PDF parsing: Docling and pypdfium2

- **Date:** 2026-12-02
- **Result:** **Docling's quality is clearly better on tables and text; it works offline; model licenses are permissive. It is slow on pages with tables and pictures, so QA-5 must change.** The user's comparison confirms it: Docling is better on 9 of 9 documents.
- **Models:** Docling layout model Heron (Apache-2.0) and TableFormer (CDLA-Permissive-2.0), downloaded once with `docling-tools models download` into `tmp/models/docling/` (~670 MB, including an ONNX copy of the layout model).
- **Documents** (`tmp/spike-docs/`, not committed): BERT paper (arXiv 1810.04805), IRS Form 1040 instructions, NIST SP 800-63B-4, Raspberry Pi RP2040 datasheet, UN report A/79/1 in English and Russian, Bank of Russia banking sector review (2024 Q4), Bosch and Electrolux washing machine manuals in Russian. Rosstat could not be downloaded (its TLS certificate is issued by the Russian national CA, which the system does not trust; TLS checks were not turned off), and a Bank of Russia report returned HTTP 403; the UN report and the banking sector review replace them.
- **Method:** [`spike/s5_parse.py`](../spike/s5_parse.py): the first 20 pages of each document (176 pages in total), each parser in its own worker process; Docling with OCR off, table structure on, models from the local directory, `HF_HUB_OFFLINE=1`, and every socket connection in the worker blocked and counted. Outputs side by side in `tmp/s5/` (`<file>.docling.md`, `<file>.pypdfium2.md`).

| Document (20 pages, BERT 16) | Docling s/page | Docling tables | pypdfium2 s/page |
|---|---|---|---|
| BERT (two columns, tables) | 1.39 | 8 | 0.01 |
| IRS 1040 instructions (three columns) | 0.83 | 3 | 0.01 |
| NIST SP 800-63B-4 | 1.18 | 4 | 0.01 |
| RP2040 datasheet (register tables, diagrams) | **3.88** | 15 | 0.02 |
| UN A/79/1, English | 0.79 | 1 | 0.01 |
| UN A/79/1, Russian | 0.70 | 0 | 0.01 |
| Bank of Russia review (Russian, charts) | 0.81 | 1 | 0.01 |
| Bosch manual (Russian, tables, pictures) | **6.03** | 6 | 0.01 |
| Electrolux manual (Russian) | 1.03 | 10 | 0.01 |
| **All 176 pages** | **1.86 on average** (median of documents 1.03) | 48 | 0.01 |

- **Docling per worker process:** model loading 8.3–8.8 s once, peak memory 1.9–2.2 GB. **pypdfium2:** ~35 MB.
- **Network:** 0 connection attempts in all 18 worker runs.

### Quality (agent's reading of the public outputs)

- **Tables:** Docling rebuilds them correctly as Markdown tables, for example the BERT GLUE table (header with training set sizes, all rows and columns) and the settings table of the Bosch manual (row "1:30 1 - 24 / Продолжительность программы / после выбора программы…"). pypdfium2 gives the cell text line by line without structure, so rows and columns lose their link, and the table caption runs into the body text that follows.
- **Lost characters in pypdfium2:** in PDFs whose fonts have no Unicode mapping for ligatures, pypdfium2 returns a control character (`\x1f`) instead of "fi"/"fl": "file" becomes "\x1fle". Control characters in the pypdfium2 output: BERT 332, IRS 267, Russian UN report 298, Bosch 34, others 1–2; Docling: 0. Such words cannot be found by full-text search.
- **Reading order:** on these documents both parsers keep the column order; apart from the lost ligatures, pypdfium2's text on the three-column IRS pages continues correctly.
- **Docling's weak spots:** a table of contents with dotted leaders is read as a garbled table; words hyphenated at line ends stay split ("темпера- тура"); pictures leave `<!-- image -->` placeholders. All three are handled in normalization (ADR-0007), and the table of contents can be dropped.

### Findings

- **`layout` as the default parser is confirmed** (ADR-0007): better tables, no lost characters.
- **`fast` needs a fix before it is used as a fallback:** control characters from lost ligatures have to be detected (an indexing note "text may be damaged") and, where safe, repaired; otherwise full-text search misses those words.
- **Speed depends on the content:** text pages take ~0.7–1.4 s, pages with many tables or pictures 4–6 s.
- **Workers should be long-lived:** model loading costs ~8.5 s per process, so one worker parses many files rather than one process per file. Memory limits for Docling workers start at ~2.5 GB.
- **QA-5 estimate (one worker, CPU):** 1,000 typical documents of ~30 pages (30k pages) at 1.9 s/page take ~16 hours; the design point (100k pages) ~2 days. Parallel workers (S8) and the GPU in an exclusive indexing run (FR-F5) shorten this; the full indexing is a one-time cost, later runs parse only changes.
- **Licenses:** both model licenses (Apache-2.0, CDLA-Permissive-2.0) are compatible with MIT distribution; the models are downloaded by the user, not shipped.

### User's comparison

- **Date:** 2026-12-02. The user compared `tmp/s5/*.docling.md` with `tmp/s5/*.pypdfium2.md` for all 9 documents.
- **Verdict: Docling is better on 9 of 9 documents; on none is it worse.** Pass criterion (Docling clearly better on most of the sample) met.

| Document | Verdict | User's notes |
|---|---|---|
| BERT | Docling better | pypdfium2 leaves hyphens inside words, makes paragraphs out of pieces of sentences, loses tables |
| IRS 1040 instructions | Docling better | |
| NIST SP 800-63B-4 | Docling better | Both outputs contain HTML comments: page markers (pypdfium2 output of the spike) and image placeholders (Docling) |
| RP2040 datasheet | Docling better | pypdfium2 has problems with tables |
| UN A/79/1, English | Docling better | |
| Bosch manual | Docling better | Docling is not perfect here either: where the PDF has icons, it merges symbol characters into the text; the same characters appear when the text is copied from the PDF |
| Bank of Russia review | Docling better | |
| Electrolux manual | Docling better | A well-made PDF: despite icons, copied text has no stray characters; both parsers get the text |
| UN A/79/1, Russian | Docling better | With hyphenation, line-paragraphs and missing headings solved, pypdfium2 could handle this file |

User's conclusions:

- **pypdfium2's main problems besides tables and hyphenation:** every visual line ends with a line break, so unfinished sentences become separate "paragraphs", and **it does not detect headings**, so its chunks get no heading path (breadcrumbs) for citations and context.
- **pypdfium2 fits plain text without layout:** for example a novel or a collection of stories without pictures and formatting.
- **Text is rarely lost; coherence is.** The result depends on the text inside the PDF: if text copied from the PDF is broken, Docling cannot fix it either. Only visual methods (rendering and OCR) could, which is out of scope.
- **Noise:** much more in pypdfium2 (line breaks, hyphens); in Docling, symbol characters from icons when the PDF carries them as text.

### Changes (S5)

- ADR-0007: long-lived Docling workers; normalization also drops the table of contents, image placeholders and other markup comments, joins words split by hyphens (also inside table cells), and removes symbol characters from icon fonts (for example Unicode private-use characters); `fast` detects and reports lost characters, joins lines into paragraphs, and takes headings from the PDF outline where there is one. `fast` is the right override for plain text such as fiction.
- QA-5: replace "1,000 typical documents within 1 hour" with a target based on these numbers and S8 (worker count).

## S6. Scan, header and footer rules

- **Date:** 2026-12-02
- **Result:** **passed.** One rule classifies every file correctly, including a mixed file; the header and footer rule finds the running headers and page numbers.
- **Method:** [`spike/s6_rules.py`](../spike/s6_rules.py) over the 9 sample PDFs, two synthetic scans (6 pages each, rendered to images with no text layer: `scan-en-nist.pdf`, `scan-ru-un.pdf`) and a mixed file (`mixed-scan.pdf`: 10 NIST text pages with 3 scanned pages inserted as pages 4–6). Labels: the scans and pages 4–6 of the mixed file are scanned; nothing else is.

**Scan rule:**

- A page is a **scanned page** if it has fewer than **50** characters of text **and** images cover at least **50 %** of its area.
- A file is a **scan** if at least **50 %** of its pages are scanned pages; it is not indexed (FR-5).
- A file with some scanned pages is indexed, and an indexing note lists the scanned pages (FR-6).

| File | Pages | Pages < 50 chars | Scanned pages | Verdict |
|---|---|---|---|---|
| `scan-en-nist.pdf`, `scan-ru-un.pdf` | 6, 6 | 6, 6 | 6, 6 | scan ✅ |
| `mixed-scan.pdf` | 13 | 3 | 3 (pages 4, 5, 6) | partial ✅ |
| Bosch, Electrolux, Bank of Russia, UN (en, ru) | 52, 44, 38, 28, 35 | 3, 2, 1, 1, 1 | 0 | text ✅ |
| BERT, IRS, NIST, RP2040 | 16, 126, 129, 615 | 0 | 0 | text ✅ |

- The image check matters: text documents have a few pages with almost no text (covers, blank pages, full-page pictures with little area), which a character count alone would flag. The thresholds are not sensitive: 20, 50 or 100 characters give the same verdicts.

**Header and footer rule:**

- Candidates are the first and last 3 lines of each page, with digits replaced by `#`. A candidate that appears on at least half of the pages (and the document has at least 4 pages) is a header or footer and is removed.
- Found: page numbers (`#`) in 6 documents; `NIST SP #-#B-#`, `July #`, `Digital Identity Guidelines` (NIST); `RP# Datasheet`; `A/#/#` (UN). Nothing that looks like body text.
- **Docling already removes most running headers** (it labels them as page furniture): `NIST SP 800-63B` appears 0 times in Docling's output vs 20 in pypdfium2's, `RP2040 Datasheet` 1 vs 21. It missed some in the UN report (8 of ~18). So the rule is needed for `fast` and as a safety net after `layout`.

## S7. Characters per token

- **Date:** 2026-12-02
- **Result:** **a single ratio works but wastes chunk size; count real tokens instead** (the plan's fallback).
- **Method:** [`spike/s7_tokens.py`](../spike/s7_tokens.py): the Docling Markdown of the sample documents (S5), whitespace collapsed, cut into chunks of 1,600 characters (up to 40 per document), tokens counted with the bge-m3 tokenizer through `llama-server` (`/tokenize`).

| Text | Chunks | Characters per token: median | 5th percentile | 400 tokens ≈ (95 % fit) |
|---|---|---|---|---|
| English, as parsed | 178 | 3.93 | 1.07 | 427 characters |
| English, table-of-contents dot leaders removed | 161 | 4.03 | 2.71 | 1,082 characters |
| Russian, as parsed | 94 | 3.95 | 2.50 | 1,000 characters |
| Russian, dot leaders removed | 91 | 3.99 | 3.17 | 1,267 characters |

Per document (median, dot leaders removed): BERT 3.83, IRS 4.09, NIST 4.32, **RP2040 2.99** (minimum 1.74), UN en 4.86, Bosch 4.14, Bank of Russia 3.54, Electrolux 3.74, UN ru 4.45.

### Findings

- **Prose costs about 4 characters per token in both languages:** the bge-m3 tokenizer is as efficient for Russian as for English.
- **Technical content is 2–4 times more expensive:** register tables, hex values and identifiers in the RP2040 datasheet go down to 1.7 characters per token. A table of contents with dot leaders goes down to ~1 (every dot is a token); it is dropped in normalization anyway (S5).
- **A fixed ratio is a poor fit:** to keep 95 % of chunks within 400 tokens, the ratio must be ~2.7 (English) or ~3.2 (Russian), which makes ordinary prose chunks only ~270–320 tokens.
- **Counting real tokens is cheap:** the bge-m3 tokenizer is a `tokenizer.json` file that the `tokenizers` library (already installed with Docling) reads offline, or `llama-server`'s `/tokenize` endpoint. Either gives exact sizes.

### Changes (S6, S7)

- ADR-0007: the scan rule and the header and footer rule above, with their thresholds as settings; chunk sizes are counted in real bge-m3 tokens (with the `tokenizers` library and the model's `tokenizer.json`, so parsing workers do not depend on `llama-server`) instead of a characters-per-token ratio.

## S8. Memory and indexing next to the chat (Q1)

- **Date:** 2026-12-02
- **Result:** **measured.** The core's own footprint fits in 16 GB with a small prompt cache and one parsing worker; 32 GB is comfortable. Indexing and chat compete for the CPU, which slows both.
- **Machine:** 8 physical cores (16 logical), 63.8 GB RAM, of which 35.8 GB were in use before the test (the user's applications plus `llama-server` with its models loaded).
- **Method:** [`spike/s8_memory.py`](../spike/s8_memory.py). For 1, 2 and 4 long-lived Docling workers (8, 4 and 2 threads each): parse the first 10 pages of the 9 sample PDFs (90 pages), while one thread runs the S2 agent tasks (v2) without pause and another sends embedding requests of 32 chunks without pause, as during an indexing run while someone chats. A sampler records system memory and the memory (RSS) of `llama-server` and the workers every 0.5 s. `llama-server` as in S3 (LLM on the GPU with 64k context and two slots, reranker on the GPU, embeddings on the CPU, `cache-ram = 16384`).

| Workers | Pages/min | Peak RSS of workers | Peak RSS of `llama-server` | LLM tokens/s | Agent task (median) | Embeddings, chunks/s | Answers correct |
|---|---|---|---|---|---|---|---|
| idle (S2–S3) | — | — | ~7.5 GB | ~51 | 7.6–8.9 s | ~13 | — |
| 1 | 20.2 | 1.9 GB | 14.8 GB | 29.9 | 13.9 s | 2.7 | 14/14 |
| 2 | **25.2** | 3.1 GB | 19.0 GB | 29.6 | 12.6 s | 2.6 | 10/10 |
| 4 | 23.0 | 6.2 GB | 21.0 GB | 29.5 | 17.2 s | 2.6 | 13/13 |

Peak system memory: 39.6, 41.4 and 42.8 GB (3.8–7.0 GB above the level before the test).

### Findings

- **A Docling worker needs ~1.5–1.9 GB.** More workers do not help much on 8 cores: 2 workers parse 25 % faster than 1, 4 workers are slower than 2. Pages/min here include model loading (~8.5 s per worker) and the competition with the chat and embeddings.
- **`llama-server`'s memory grows with its prompt cache** (`cache-ram`, 16 GB in the user's preset): from ~7.5 GB idle to 21 GB after ~40 agent tasks. With the models alone (LLM process ~5.4 GB, embedding model ~0.9 GB, reranker ~0.9 GB, router ~0.2 GB) it is ~7.5 GB; the rest is the cache, which is a setting.
- **Indexing and chat share the CPU:**
  - LLM generation drops from ~51 to ~30 tokens/s and agent tasks take ~1.5–2 times longer; answers stay correct;
  - **embeddings drop from ~13 to ~2.6 chunks/s**, which would make the embedding step, not parsing, the bottleneck of an indexing run during the day.
- **Indexing throughput during the day:** ~20–25 pages/min, i.e. ~20–25 hours for 1,000 documents of ~30 pages. Without the chat, parsing runs at ~32 pages/min per worker (S5), and the GPU in an exclusive indexing run (FR-F5) is the real speed-up.

### Minimum RAM (Q1)

| Part | Memory |
|---|---|
| `llama-server` with the three models | ~7.5 GB |
| Its prompt cache (`cache-ram`) | as configured: 2–4 GB is enough for two slots of 32k |
| One Docling worker | ~2 GB |
| Core, GUI, OS | ~4–6 GB |
| **Total** | **~16–20 GB** |

- **Minimum: 16 GB** with `cache-ram` ≤ 2–4 GB and one parsing worker. **Recommended: 32 GB** (two workers, larger prompt cache, room for other applications).

### Changes (S8)

- QA-1: minimum RAM 16 GB, recommended 32 GB (resolves Q1).
- QA-5: targets from S5 and S8 (one-time full indexing of the design point takes days on CPU; faster in an exclusive run on the GPU).
- ADR-0007: default 2 parsing workers on 8 cores (a setting), each with `cores / workers` threads; indexing runs at a lower OS priority than the chat, so the chat keeps the CPU first (not measured yet).
- Recommended `llama-server` settings for the product: `cache-ram` 2–4 GB instead of 16 GB.

## S9. Tauri network client

- **Date:** 2026-12-02
- **Result:** **passed.** The Rust side of a Tauri app connects to the core over TLS with a pinned certificate, rejects any other certificate, reads the SSE stream and passes the events to the frontend in order; the webview itself cannot reach the core.
- **Environment:** Rust 1.100.1 (`stable-x86_64-pc-windows-msvc`, installed with rustup for this check), Visual Studio Build Tools 2022, WebView2 158, Tauri 2.
- **Method:**
  - [`spike/s9_server.py`](../spike/s9_server.py): FastAPI on uvicorn at `127.0.0.1:9443` with a self-signed certificate (ECDSA P-256) and a stream of 20 numbered events (`reasoning_delta`, `tool_call`, `tool_result`, `answer_delta`, `done`), with `after=N` to resume; FastAPI's built-in SSE.
  - [`spike/s9-tauri/`](../spike/s9-tauri/): a minimal Tauri app. The Rust command uses reqwest with rustls and a custom certificate verifier that accepts only the certificate whose SHA-256 fingerprint is pinned; it parses SSE and sends each event over a `tauri::ipc::Channel`. The frontend is plain HTML and JavaScript under a strict Content Security Policy (no inline scripts), with only `core:default` permissions.
  - An autotest mode: the frontend runs the checks itself and reports through the Rust side to stdout.
  - Built with plain `cargo build` (the frontend is embedded through the `custom-protocol` feature); the Tauri CLI was not needed.

| Check | Result |
|---|---|
| Stream with the pinned fingerprint | **20 of 20 events, in order**, last one `done`, 1.26 s (the server sends one event every 50 ms) |
| Resume with `after=15` | events 16–20 ✅ |
| Wrong fingerprint | **rejected** during the TLS handshake: "host certificate does not match the pinned fingerprint" ✅ |
| `fetch` to the core from the webview | **blocked** ("Failed to fetch": CSP and the self-signed certificate) ✅ |

| Size | |
|---|---|
| Rust code (`main.rs`) | 148 lines, 127 without blanks and comments, of which ~50 are the certificate verifier |
| Frontend code (`main.js`) | 56 lines |
| First build (debug) | 1 min 37 s, 269 crates, `target/` 2.1 GB |
| App (debug build) | 17 MB |

### Findings

- **The design in ADR-0004 and ADR-0005 works:** the GUI talks to the core only through the Rust side, which pins the host certificate, and the frontend gets the events over a Tauri channel.
- **The Rust part is small and reviewable:** the verifier follows the rustls API one to one, and the SSE parsing is ~25 lines. The developer's lack of Rust knowledge is not a blocker for this part.
- **SSE needs no special client:** a byte stream split on blank lines is enough.
- **Not covered here:** client authentication with the Ed25519 key (challenge-response, ADR-0005), reconnecting after the core restarts, and cancellation. They use the same client and are built during implementation.
- **Tooling:** the Tauri app needs the Rust toolchain, Build Tools and WebView2 on Windows; `target/` grows to several GB, so it must stay git-ignored.
