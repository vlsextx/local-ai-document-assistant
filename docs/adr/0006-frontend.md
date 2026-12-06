# ADR-0006: Frontend

- Status: accepted
- Date: 2026-12-01

## Context

- **C-2:** the GUI is a Tauri app with a TypeScript frontend; the framework was left open.
- **FR-14 to FR-17:** chat with streamed reasoning and answer, collapsible tool calls and results, citations, sources view, index status, indexing notes, settings, and a stop button. Host mode adds the list of users and keys and the pairing window (DM-5, DM-6).
- **FR-18:** the GUI is in English and Russian, switchable in the settings, ready for more languages. AGENTS.md: user-facing text is loaded from translation files, not hard-coded.
- The frontend does not call the core directly. It gets data and events from the Rust side of the Tauri shell over IPC ([ADR-0004](0004-api-and-event-transport.md)).
- The developer knows Angular; React and Vue are unknown. Much of the code is written with an agent and reviewed by the developer. Timeline: 5 weeks (C-5).

## Decision

| Purpose | Choice |
|---|---|
| Framework | **Angular**, current stable major version, standalone components and signals |
| UI components | **Angular Material** |
| Translations | **Transloco**, runtime language switch |
| Package manager | **npm** |
| Formatting | **Prettier** |
| Linting | **angular-eslint** |
| Type checking | TypeScript in strict mode (`tsc` / `ng build`) |
| Tests | The default test runner of the Angular CLI version in use |

### Why

- **Angular:** the developer can review the code with confidence, which matters most when an agent writes much of it. It includes routing, forms, dependency injection and HTML sanitization. Bundle size does not matter for a desktop app. Signals fit streamed updates. Alternatives: React (largest ecosystem, ready-made chat components, but unknown to the developer), Vue (unknown to the developer). The chat here is specific (reasoning, tool calls, citations), so ready-made chat components would save little.
- **Angular Material:** the official component library, consistent and accessible. Alternatives: PrimeNG (more components, uneven quality), no library (more work).
- **Transloco:** Angular's built-in i18n works at build time (one build per language), so the language cannot be switched at run time. Transloco loads translation files at run time.

## Consequences

### Displaying untrusted content

Answers and tool results contain text from documents, so they are untrusted: a prompt injection in a document can make the model output HTML or script. In a Tauri webview, script has access to IPC, so XSS is more dangerous than in a browser.

- Markdown from the model and from documents is rendered to HTML and sanitized; it is never inserted without Angular's sanitization (no `bypassSecurityTrust*` for this content).
- Tauri runs with a strict Content Security Policy: no inline scripts, no remote sources. Inline styles are allowed (`style-src 'unsafe-inline'`), because Angular adds component styles at run time; Tauri is told not to add nonces to `style-src`, since a nonce would turn `'unsafe-inline'` off.
- Tauri capabilities allow the frontend to call only the application's own IPC commands.
- The spike (S9) ran a Tauri app with this setup: a CSP without inline scripts, only `core:default` permissions, events from the Rust side over a Tauri channel, and `fetch` from the webview to the core blocked.

### Translations

- Translation files live in the frontend source tree, one per language (`en`, `ru`). English is the source language. Adding a language means adding a file.
- No user-facing text is written in templates or code directly; the linter or a test checks for missing keys where the tools allow it.
- Messages that come from the core (for example indexing notes, FR-6) are sent as codes with parameters, not as finished text, so the GUI can translate them.

### Tooling and `just check`

- The `justfile` recipes run the checks for the core, the frontend and the Tauri shell (`fmt`, `fmt-check`, `lint`, `typecheck`, `test`). The frontend lives in `app/` and the shell in `app/src-tauri/`; the frontend checks are npm scripts in `app/package.json`, the shell checks are `cargo fmt`, `cargo clippy -D warnings` and `cargo test`.
- Vitest on Windows fails with "failed to find the runner" when it is started from a path with a lower-case drive letter (`d:\...`). `just` normalizes the path, so `just test` works; when running `ng test` directly, open the terminal at `D:\...`.
- Node.js is needed for development; it is already needed for pyright ([ADR-0002](0002-python-tooling.md)).

### Types

The event types are written by hand in TypeScript and kept in sync with the Pydantic models in the core ([ADR-0001](0001-core-language.md)).
