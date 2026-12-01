# ADR-0007: Parsing and chunking

- Status: accepted
- Date: 2026-12-01

## Context

- **FR-1:** PDF and Markdown.
- **FR-5, FR-6:** scanned PDFs are detected and skipped; problems are reported as indexing notes.
- **FR-10:** citations name the file, the page or heading, and the text span.
- **FR-11:** the agent can read neighbouring fragments.
- **FR-19:** a layout-aware PDF parser by default, a fast parser as an option, overrides by path, fallback to the fast parser.
- **QA-9:** untrusted files are parsed safely, in separate worker processes ([ADR-0001](0001-core-language.md)).
- **C-3:** fully offline; models are downloaded once, explicitly.
- The roadmap asks for a deterministic parsing layer: the same file with the same settings gives the same chunks.
- Many target documents are manuals and specifications with tables and multi-column pages. Search quality matters more than indexing speed (QA-5 is revised after the spike).
- The project is MIT-licensed, so AGPL and GPL libraries are not used.

## Options for PDF

| Option | For | Against |
|---|---|---|
| pypdfium2 | pdfium (as in Chrome): fast, robust, text per page, character positions, PDF outline. Apache/BSD | No layout analysis: tables lose their structure, multi-column text can come out in the wrong order |
| pdfplumber (pdfminer) | Detailed layout, rule-based tables | Pure Python, much slower; weaker than model-based layout |
| **Docling** | Layout model (Heron) and table model (TableFormer): reading order, headings, tables as structure, page of every element. MIT, models Apache-2.0 | Slow on CPU (about 0.6 s per page for layout, plus 2–6 s per table, without OCR, per the Docling reports); heavy dependencies (PyTorch) |
| PyMuPDF, marker, MinerU | — | Rejected: AGPL or GPL |

## Decision

### Two PDF parsers

| Parser | Library | Use |
|---|---|---|
| `layout` (default) | **Docling**, OCR off, on CPU | Manuals, specifications, anything with tables or columns |
| `fast` | **pypdfium2** | Simple text (for example books), chosen by an override; fallback for `layout` |

- **Settings:** a default parser and overrides by path or pattern, in the same style as the exclusions (FR-7).
- **Scan check first.** Before any parser runs, pypdfium2 counts the extractable characters per page, so scans (FR-5) are skipped without the expensive layout analysis. The exact rule is set in the spike.
- **Fallback.** If `layout` fails or runs out of time on a file, the file is parsed with `fast`, and an indexing note says so (FR-6, FR-19). The file stays searchable.
- **Models offline.** Docling's models are downloaded once by an explicit user action and loaded from a local directory (`artifacts_path`). The core never lets Docling download anything at run time (C-3).
- **GPU** is not used for parsing in the MVP: the LLM needs it (driver 4). An exclusive indexing mode that uses the GPU is FR-F5.
- **Section headings in citations:** from Docling's layout (headings) with `layout`; from the PDF outline, if the file has one, with `fast`. Without either, a citation names only the page.

### Markdown

- **markdown-it-py** (CommonMark, MIT). It gives a token tree with line numbers, so a citation is the heading path plus a line range. YAML front matter is handled by a plugin and is not indexed as body text.
- **UTF-8 only** (with or without BOM). A file in any other encoding gets an indexing note. Plain text files in legacy encodings are FR-F4.

### Text normalization

Before chunking: Unicode NFC, joining words hyphenated at line ends, collapsing whitespace, and removing repeated page headers and footers (lines that repeat on most pages; the rule is set in the spike). Stemming for full-text search is a separate step ([ADR-0003](0003-storage.md)).

### Chunking

- **Structure-aware.** Markdown is split by headings, then large sections by paragraphs. PDF is split by the elements the parser returns (paragraphs, list items, tables).
- **A PDF chunk never crosses a page boundary,** so every citation is one page. A paragraph that continues on the next page ends up in two chunks. To make up for it:
  - neighbouring chunks overlap a little (~10–15 %);
  - the agent's "read neighbouring fragments" tool (FR-11) crosses page boundaries, and its description tells the agent to use it when a fragment looks cut off.
- **Tables** are stored as Markdown tables. A table that does not fit in one chunk is split by rows, and each part repeats the header row.
- **Size:** target **400 tokens**, measured in characters with a conservative characters-per-token ratio, because counting real tokens would need the embedding model's tokenizer. Russian text has more tokens per character than English; the ratio is checked against the real tokenizer in the spike. Size and overlap are configuration values with no GUI in the MVP; tuning them is later work.

### Parsing profile and reindexing

- A document's **parsing profile** is its parser, the parser version and the chunking parameters. The registry stores it for each document ([ADR-0003](0003-storage.md)).
- If a document's current profile differs from the stored one, the document is **stale**. The next incremental run reparses and re-embeds only stale documents. Search keeps working on the old chunks until then.

  | Change | What is reprocessed |
  |---|---|
  | Parser override for some paths | Only the files under those paths |
  | Parser version or chunking parameters | All files, incrementally |
  | Embedding model | Full rebuild (vectors of different models do not mix) |

- A file moved to a path with a different parser override is reparsed (FR-4 reuses the index only when the profile is the same).
- An embedding cache keyed by chunk text could avoid recomputing unchanged chunks; it is not part of the MVP.

### Safe parsing (QA-9)

- Each file is parsed in a worker process with limits: a time limit, a maximum file size, a maximum page count and a memory limit. A worker that hits a limit is killed; the file gets an indexing note and the run continues.
- The time limit works the same on every OS. The memory limit is OS-specific (`resource` on Linux, Job Objects on Windows); a simple cross-platform option is to watch the worker's memory and kill it. Chosen during implementation.
- Docling workers need much more memory than pypdfium2 workers, so fewer of them run in parallel.

## Consequences

- **Dependencies:** `docling` (with PyTorch, CPU build), `pypdfium2`, `markdown-it-py` with plugins. Docling makes the install much bigger.
- **To check in the spike:**
  - Docling and PyTorch on Python 3.14, Windows and Linux ([ADR-0002](0002-python-tooling.md));
  - Docling's quality on real manuals with tables and columns, compared with pypdfium2;
  - Docling's speed and memory per worker on CPU, to revise QA-5;
  - the licenses of the Docling model files that are actually downloaded;
  - the scan detection rule, and the header and footer rule;
  - the characters-per-token ratio for English and Russian.
- **Determinism:** the parser and model versions are pinned (lock file, model files). Parsing tests compare the chunks of sample files with expected output.
