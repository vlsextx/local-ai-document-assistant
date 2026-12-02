# ADR-0001: Python for the core

- Status: accepted
- Date: 2026-12-01

## Context

The core is a headless service (architecture driver 1 in [requirements.md](../requirements.md)). It parses documents, stores the index and sessions, runs hybrid search, orchestrates the agent, serves the MCP server and streams events to the GUI. The models run in `llama-server` (C-1), so the core does not do heavy computation itself: most of its work is parsing, storage, I/O and orchestration.

The main forces:

- **Timeline.** 5 weeks for the roadmap (C-5).
- **Team skills.** The developer knows Python (intermediate, used recently) and TypeScript (Angular). Rust is unknown.
- **Libraries.** PDF text extraction with page mapping (FR-1, FR-10), BM25 with Russian stemming (FR-8, FR-9), vector search (driver 6), MCP (FR-13), evals (QA-7).
- **Cross-platform** (C-4) and a core that runs as a separate process (DM-1).
- **Distribution.** For the project stage, installing and running from source with step-by-step instructions and a troubleshooting section is enough. It is assumed that at least one user in the family or group can follow them.

## Options

1. **Python.** The most mature libraries for PDF (pypdfium2, pdfplumber), MCP (official SDK) and evals. The weak points are packaging a cross-platform daemon and the GIL.
2. **Rust.** The best end product: one binary, tantivy (BM25 with a built-in Russian stemmer), rustls, the same language as the Tauri shell. But the developer does not know Rust, and the pure-Rust PDF parsers are weaker than pdfium.
3. **TypeScript (Node).** The same language as the frontend, so event types could be shared. Weaker for PDF and evals; Russian stemming for BM25 has to be built by hand.

## Decision

The core is written in **Python**.

- It fits the timeline and the developer's skills best, and it has the strongest libraries for the core's tasks.
- Its main weakness, packaging, does not matter at this stage, because distribution is from source (see Context). `llama-server` has to be installed per OS anyway, so a single-binary core would not give a single-file install.

## Consequences

- **Typing.** Type hints everywhere, checked by a static type checker in strict mode as part of `just check`. API events and settings are typed models (for example Pydantic). The TypeScript types for the events in the GUI are written by hand; no code generation from a schema.
- **Parsing runs in separate worker processes.** This keeps indexing from blocking the API (GIL) and lets the core put resource limits on parsing untrusted files (QA-9).
- **Dependency licenses.** The project is MIT-licensed, so AGPL libraries (for example PyMuPDF) are avoided. pdfium-based parsing (pypdfium2) is the default candidate.
- **Russian full-text search.** SQLite FTS5 has no Russian stemmer, so stemming has to be done in the core (for example, store stemmed text for FTS) or another full-text engine is needed. This is decided together with storage.
- **The Tauri shell still needs the Rust toolchain to build.** The GUI talks to the core over the network API, the same way as a remote client (driver 1). The Rust code in the shell is small, but not only generated: it includes the network client to the core ([ADR-0004](0004-api-and-event-transport.md)).
- **Distribution.** Install and run from source with an install script; the README gets installation and troubleshooting sections. Packaging into a standalone executable is postponed.
- **Open, decided separately:** Python version and tooling (package manager, formatter, linter, type checker, test framework), web framework, storage.
