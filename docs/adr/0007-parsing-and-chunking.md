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
- **Scan check first.** Before any parser runs, pypdfium2 checks every page, so scans (FR-5) are skipped without the expensive layout analysis:
  - a page is a **scanned page** if it has fewer than **50** characters of text **and** images cover at least **50 %** of it (the image check keeps covers and blank pages from counting as scans);
  - a file is a **scan** if at least **50 %** of its pages are scanned pages; it is not indexed;
  - a file with some scanned pages is indexed, and an indexing note lists those pages (FR-6);
  - the thresholds are settings. The rule classified every labelled file in the spike, including a mixed file (S6).
- **Fallback.** If `layout` fails or runs out of time on a file, the file is parsed with `fast`, and an indexing note says so (FR-6, FR-19). The file stays searchable.
- **Models offline.** Docling's models are downloaded once by an explicit user action and loaded from a local directory (`artifacts_path`). The core never lets Docling download anything at run time (C-3).
- **GPU** is not used for parsing in the MVP: the LLM needs it (driver 4). An exclusive indexing mode that uses the GPU is FR-F5.
- **Section headings in citations:** from Docling's layout (headings) with `layout`; from the PDF outline, if the file has one, with `fast`. Without either, a citation names only the page.
- **What `fast` needs beyond plain extraction** (spike S5): pypdfium2 ends every visual line with a line break and finds no headings, and in some PDFs it returns a control character instead of a ligature ("file" becomes "\x1fle"). So `fast` joins lines into paragraphs, takes headings from the PDF outline, and detects control characters: the file gets an indexing note "text may be damaged", and known ligature cases are repaired where it is safe. `fast` is the right override for plain text without layout, such as fiction.
- **Docling was better on all 9 sample documents** in the user's comparison (S5); `layout` stays the default.

### Markdown

- **markdown-it-py** (CommonMark, MIT). It gives a token tree with line numbers, so a citation is the heading path plus a line range. YAML front matter is handled by a plugin and is not indexed as body text.
- **UTF-8 only** (with or without BOM). A file in any other encoding gets an indexing note. Plain text files in legacy encodings are FR-F4.

### Text normalization

Before chunking:

- Unicode NFC, collapsing whitespace.
- Joining words hyphenated at line ends, also inside table cells ("темпера- тура").
- Removing the table of contents (lines with dot leaders; Docling also reads it as a garbled table), markup comments such as image placeholders, and symbol characters from icon fonts (for example Unicode private-use characters), which Docling merges into the text when the PDF carries icons as text.
- Removing repeated page headers and footers: candidates are the first and last 3 lines of each page, with digits replaced by `#`; a candidate that appears on at least half of the pages of a document with at least 4 pages is removed. Docling already drops most of them; the rule is needed for `fast` and as a safety net (S6).

Stemming for full-text search is a separate step ([ADR-0003](0003-storage.md)).

### Chunking

- **Structure-aware.** Markdown is split by headings, then large sections by paragraphs. PDF is split by the elements the parser returns (paragraphs, list items, tables).
- **A PDF chunk never crosses a page boundary,** so every citation is one page. A paragraph that continues on the next page ends up in two chunks. To make up for it:
  - neighbouring chunks overlap a little (~10–15 %);
  - the agent's "read neighbouring fragments" tool (FR-11) crosses page boundaries, and its description tells the agent to use it when a fragment looks cut off.
- **Tables** are stored as Markdown tables. A table that does not fit in one chunk is split by rows, and each part repeats the header row.
- **Size:** target **400 tokens**, counted with the real bge-m3 tokenizer: the `tokenizers` library (already a Docling dependency) with the model's `tokenizer.json`, downloaded together with the model (C-3), so parsing workers do not depend on `llama-server`. A fixed characters-per-token ratio does not fit: prose is ~4 characters per token in both English and Russian, technical tables go down to 1.7 (S7). Size and overlap are configuration values with no GUI in the MVP; tuning them is later work.
- **Breadcrumbs.** Each chunk keeps its document title and heading path (up to 3 levels below the title, length limited) in a **separate field**, not in the chunk text, so the text spans for citations (FR-10) stay exact. The breadcrumbs are prepended (`Title > Heading 1 > Heading 2`) to the text that is embedded and to the fragments shown to the agent, and indexed for full-text search as a separate field with a lower weight, so heading words do not inflate the score of every chunk of a section. They count towards the token budget of the chunk. Their effect is measured on the eval set ([ADR-0008](0008-model-layer-and-agent-loop.md)).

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
- **Workers are long-lived:** loading the Docling models takes ~8.5 s, so one worker parses many files. A worker needs ~2 GB (memory limit ~2.5 GB); a pypdfium2 worker ~35 MB.
- **Two workers by default** on 8 cores, each with `cores / workers` threads (a setting). More workers did not help in the spike: 2 workers parsed 25 % faster than 1, 4 were slower than 2 (S8).
- **Indexing runs at a lower OS priority than the chat.** Indexing and the chat share the CPU: in the spike the LLM slowed from ~51 to ~30 tokens/s and embeddings from ~13 to ~2.6 chunks/s while Docling ran (S8).

## Consequences

- **Dependencies:** `docling` (with PyTorch, CPU build), `pypdfium2`, `markdown-it-py` with plugins, `tokenizers`. Docling makes the install much bigger: the spike environment took ~1.5 GB.
- **Checked in the spike** ([results](../spike-results.md), S1, S5–S8):
  - Docling and PyTorch install on Python 3.14 on Windows; Linux is checked in CI, with PyTorch from the CPU-only index;
  - Docling is better than pypdfium2 on all 9 sample documents; no network access at run time;
  - Docling takes 1.9 s per page on average (0.7–6 s), ~2 GB per worker; QA-5 was revised;
  - model licenses: Heron Apache-2.0, TableFormer CDLA-Permissive-2.0, both compatible with MIT;
  - the scan rule and the header and footer rule above;
  - characters per token: see Chunking.
- **Determinism:** the parser and model versions are pinned (lock file, model files). Parsing tests compare the chunks of sample files with expected output.
