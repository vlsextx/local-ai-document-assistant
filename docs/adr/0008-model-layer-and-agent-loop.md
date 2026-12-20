# ADR-0008: Model layer and agent loop

- Status: accepted
- Date: 2026-12-02

## Context

The spike ([results](../spike-results.md), S2 and S3) measured the model layer on the reference machine (8 GB VRAM) and an agent loop with mock tools:

- One `llama-server` in router mode with a models preset serves the LLM, the embedding model and the reranker; models load on the first request.
- The LLM (`Qwen3.5-9B-DeepSeek-V4-Flash-MTP`, Q4_K_M) calls tools reliably (427 of 427 valid calls). With the agent rules below, 58 of 60 answers were correct and complete, none wrong.
- Without rules from the core, the model sometimes answered in the language of the documents, looped on open questions until the step limit, and wrote citations in many formats (`[1]`, `[Cite D5-2]`, ids with Cyrillic letters).
- Reasoning length cannot be controlled by request parameters or by the prompt. A server-level reasoning budget makes the model continue reasoning in the answer text. The model also rarely gets stuck repeating itself.
- Reranking 50 candidates takes 8 s on the CPU and 1.5–1.8 s on the GPU; 20 candidates take 0.6 s on the GPU.
- Embeddings on the CPU: 13 chunks/s idle, ~2.6 chunks/s while Docling parses (shared CPU).

Requirements involved: FR-8 to FR-11, FR-15 to FR-17, FR-20, QA-1, QA-3, QA-4, QA-7, C-1.

## Decision

### Model layer

- **One `llama-server`** (C-1) in router mode with a models preset; the core sends every request to one address and names the model:

  | Model | Device | Settings |
  |---|---|---|
  | LLM (reference: `Qwen3.5-9B-DeepSeek-V4-Flash-MTP`, Q4_K_M) | GPU | 64k context, **2 slots** (~32k per request), no reasoning budget |
  | Reranker `bge-reranker-v2-m3` (Q8_0) | GPU | — |
  | Embeddings `bge-m3` (Q8_0) | CPU | batch and micro-batch ≥ 2,048 |

- `llama-server` listens on `127.0.0.1` only (QA-8, QA-9). Prompt cache (`cache-ram`) 2–4 GB.
- The LLM is a setting: another model can replace the reference one if it passes the same agent tests.
- **The user starts `llama-server`; the core only connects** to it at an address from the settings (default `http://127.0.0.1:9931`). On start and in the index status (FR-14) the core checks that the server is reachable and serves the configured models, and the GUI shows a clear error if not. Why: less code for the MVP, and the device settings depend on the machine anyway. Starting it from the core is FR-F6.

### Retrieval for the agent

- Hybrid search: BM25 and vector results fused with reciprocal rank fusion, **top 20 reranked** on the GPU (~0.6 s), the best few returned to the agent. The numbers are settings; the eval set (QA-7) checks them.
- Embedding requests are batched (8–32 chunks).

### Agent loop

- **The answer language is stated by the core.** The core detects the language of the question and tells the model to answer in it, also when the documents are in another language.
- **Step limit 8.** On the last step the core sends the request without tools (`tool_choice: none`) and asks for an answer from what was found.
- **Compact tool results and a context budget per turn.** A tool returns a few short fragments, not whole documents: every new 30k tokens of context cost ~25 s of prompt processing.
- **Each fragment in a tool result carries a ready citation token** to copy, in the exact format the answer should use, for example `cite: [S12]`. Ids are short, made of a Latin letter and digits, so the model does not transliterate them and they are not confused with numbers in the text.
- **Sources of an answer (FR-10) come from the fragments the agent read**, which the core knows from the tool results. Citation markers in the answer text are parsed tolerantly (other brackets, prefixes such as `Cite`, ids transliterated into Cyrillic such as `[Д3-2]`) and only point at fragments; a missing marker does not lose a source.
- **Answer only from the sources.** The system prompt tells the model to answer from the fragments only, and to mark any general knowledge clearly as such (in S2 the model added unsupported safety advice to "what should I do" answers).

### Reasoning and long generations

- **The reasoning language is not set by the core.** The model reasons in whatever language it chooses; reasoning is shown as is (FR-15).
- **No reasoning budget.** Reasoning is streamed and shown as it is (FR-15); the GUI shows how long the model has been reasoning. The core never moves text between the reasoning and the answer.
- **Generation limit per request** (`max_tokens`, around 4–8k) as a guard against endless loops, not against long reasoning. A request that reaches it ends the turn with a visible "too long" event (FR-17).
- **Stop, retry and continue** are always available (FR-17, FR-20).

### Experiments for the eval set (QA-7)

Each is measured with and without the change:

1. Number of reranked candidates (10 / 20 / 30) against recall and latency.
2. Breadcrumbs (document title and heading path) in the text that is embedded and shown to the agent ([ADR-0007](0007-parsing-and-chunking.md)).
3. Citation tokens in tool results: share of answers with correct inline citations.
4. The "answer only from the sources" rule: share of answers with unsupported additions.
5. Sampler settings against repetition (llama.cpp DRY sampler, presence penalty) and repetition detection in the stream: rate of endless loops.
6. Precise tool descriptions and a "when to stop searching" criterion: number of agent steps and reasoning length.
7. The step budget shown to the model: (a) not shown, (b) the total number of steps in the system prompt, (c) (b) plus the steps left at the end of each tool result. A step is one model request, which can hold several tool calls. The number of steps left must not go into the system prompt: a prefix that changes on every step defeats the prompt cache of `llama-server`. Measured: number of agent steps, share of turns that reach the step limit, answer quality by the answer judge ([ADR-0010](0010-llama-client-judge-and-tools.md)), reasoning length.

## Consequences

- The agent loop has rules that need tests: answer language, forced final answer, step limit, generation limit, tolerant citation parsing, sources from the read fragments.
- The core owns the request parameters (`tool_choice`, `max_tokens`, model names), so the user's `llama-server` preset needs only the models and device settings.
- 64k context instead of 128k (QA-1); long contexts are expensive anyway.
- While indexing runs, the chat is ~1.5–2 times slower (shared CPU); indexing runs at a lower OS priority ([ADR-0007](0007-parsing-and-chunking.md)).
