# ADR-0003: Storage

- Status: accepted
- Date: 2026-12-01

## Context

The core stores two kinds of data with different value:

| Data | Requirements | Notes |
|---|---|---|
| Document registry: path, location, mtime, size, content hash, status, indexing notes | FR-4, FR-6, FR-7 | Derived from the documents |
| Chunks: text, page or heading, text span | FR-10 | ~200–300k rows at the design point (QA-2) |
| Full-text index (BM25) for English and Russian | FR-8, FR-9 | Needs stemming for both languages |
| Embeddings, 1024 dimensions | Driver 6 | ~1.2 GB in float32 at the design point |
| Chat sessions, messages, tool calls and results, per user | FR-12, FR-16 | **Cannot be rebuilt** |
| Authorized users and public keys | DM-5, DM-6 | **Cannot be rebuilt** |

Other forces:

- **QA-10:** an interrupted indexing run can be resumed, and the index is never left corrupted.
- **QA-4:** retrieval in under 1 s at the design point.
- **FR-11:** search can be filtered by location and date.
- **Driver 2:** databases live on a local disk of the host, not on a network share.
- The user wants to keep the databases on another partition or disk than the default one.

## Options

1. **One SQLite database: tables + FTS5 + sqlite-vec.** One ACID transaction covers a document, its chunks, its full-text entry and its vectors. But sqlite-vec has no ANN index (brute-force search only) and is pre-1.0, mostly maintained by one person. FTS5 has no Russian stemmer.
2. **LanceDB for the index + SQLite for app data.** LanceDB is an embedded, columnar store with ANN indexes, native full-text search (BM25) with configurable tokenizers, and metadata filters. There are no transactions across tables, so the core must keep the registry and the chunks consistent itself. Heavier dependencies (pyarrow).
3. **PostgreSQL + pgvector.** A separate server to install and run. Rejected: embedded storage is enough at this scale (driver 6).

## Decision

### Two stores in two directories

| Store | Engine | Content | Can be rebuilt |
|---|---|---|---|
| **Index** | LanceDB | Document registry, chunks with stemmed text and embeddings, full-text and vector indexes | Yes: delete it and run a full indexing (FR-3) |
| **App data** | SQLite (`app.db`, WAL mode) | Users, keys, chat sessions | No: this is what needs backups |

- A full rebuild of the index cannot touch the sessions or the keys.
- Each store has its own directory setting. The defaults are in the OS-specific application data directory. A setting can point to another partition or disk, but it must be a local disk (driver 2).

### Full-text search with stemming done by the core

- Before indexing, the core normalizes and stems the chunk text and stores the result in a separate column:
  - lower case, `ё` → `е`;
  - each word is stemmed by the alphabet it is written in: Cyrillic with the Russian Snowball stemmer, Latin with the English one (PyStemmer).
- The LanceDB full-text index is built on that column with stemming and stop-word removal turned **off**, so the text is stemmed only once, by the core.
- Queries are normalized and stemmed by the same function.
- Why not LanceDB's own stemming: it applies one language per index, and documents and chunks here mix English and Russian.
- Citations (FR-10) come from the original chunk text and its span, not from the stemmed column.
- Cross-lingual retrieval (FR-9) comes from the vector search (bge-m3). BM25 matches within one language.

### Content-addressed chunks

- Chunks belong to a **content hash**, not to a path. The registry maps paths to content hashes.
- A moved or renamed file (FR-4) changes one registry row; nothing is re-parsed or re-embedded.
- The index stores the embedding model identifier. If the embedding model changes, a full rebuild is required.
- Each document's chunks also depend on its parsing profile (parser, parser version, chunking parameters). A profile change makes only the affected documents stale, and they are reprocessed incrementally ([ADR-0007](0007-parsing-and-chunking.md)).

### Consistency without cross-table transactions (QA-10)

- For each document, the core first writes its chunks, then marks the document as indexed in the registry. The registry is the only source of truth about what is indexed.
- Chunks whose content hash is not marked as indexed are orphans. They are ignored by search and deleted at the start of the next indexing run, so an interrupted run is resumed by running the indexing again.
- Writes are batched, and at the end of an indexing run the core calls `optimize()` to compact the data and bring the indexes up to date. Until then, new rows are found by a slower scan (see LanceDB [reindexing](https://docs.lancedb.com/indexing/reindexing)).

## Why

- LanceDB has an ANN index, so QA-4 does not depend on brute-force speed, and it keeps the chunk text, embeddings and both indexes in one store.
- Splitting rebuildable and non-rebuildable data matches how they are handled: the index is disposable, the app data is backed up.
- Stemming in the core gives the same, deterministic result for both languages and does not depend on the full-text engine.

## Consequences

- **Consistency is the core's job.** The write order and the orphan cleanup above must be covered by tests, including a test that interrupts an indexing run.
- **Maintenance.** `optimize()` runs after every indexing run, with `cleanup_older_than` so that old versions are deleted (by default LanceDB keeps them for 7 days; at 300k rows the table took 3.5 GB). Fragment count and unindexed rows are visible in the index status (FR-14).
- **Vector index: IVF_HNSW_SQ above ~40k rows.** Exact vector search grows by ~2.5 µs per row (~0.75 s at 300k rows), so below ~40k rows no ANN index is needed. Above that, the core creates an IVF_HNSW_SQ index at the end of an indexing run: in the spike it gave recall@10 0.96 with default settings and hybrid search in 4–5 ms; building it took ~100 s at 300k rows. IVF_PQ with default settings lost too much recall (0.34) at 1,024 dimensions.
- **Hybrid search.** The core combines the BM25 and vector results itself (reciprocal rank fusion) and reranks with `llama-server` ([ADR-0008](0008-model-layer-and-agent-loop.md)). LanceDB's built-in rerankers are not used.
- **Breadcrumbs** (document title and heading path) are a separate column with its own full-text index, not part of the chunk text ([ADR-0007](0007-parsing-and-chunking.md)).
- **Checked in the spike** ([results](../spike-results.md), S1 and S4): `lancedb` and `pyarrow` install on Python 3.14 on Windows; full-text search on the pre-stemmed column finds other word forms in both languages; new rows are found before `optimize()`; filters by folder and date cost nothing extra. Use the current LanceDB API: `create_index(column, config=FTS(…))` and `config=IvfHnswSq(…)`, `list_tables()`; the older `create_fts_index()`, `create_index(metric=…)` and `table_names()` are deprecated.
- **CPU requirement:** LanceDB needs a CPU with AVX2; a separate `lancedb-compat` package exists for older CPUs.
- **Moving the data.** Changing a directory setting takes effect after the core restarts. The core does not move existing data: the index can be rebuilt, and moving `app.db` is described in the documentation.
- **Network paths.** The directory settings must point to a local disk. The documentation states it; whether the core detects and rejects network paths is decided during implementation.
