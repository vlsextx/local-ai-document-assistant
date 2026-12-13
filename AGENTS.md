# AGENTS.md

## Feedback loop

- Project commands live in the `justfile` (`just --list`).
- After making changes, run `just check`. A task is not done until it passes. It checks the core (ruff, pyright strict, pytest), the frontend (prettier, eslint, tsc, Vitest) and the Tauri shell (cargo fmt, clippy, cargo test).
- CI (`.github/workflows/ci.yml`) runs `just setup` and `just check` on Windows and Linux for every PR into `develop` and `main`.
- When adding tools (linter, tests, etc.), wire them into the matching recipe without renaming it.

## Environment

- Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 24 with npm, Rust (rustup, with clippy and rustfmt), [just](https://just.systems/). On Windows, Tauri also needs the Visual Studio C++ Build Tools.
- `just setup` installs the dependencies from the lock files (`uv sync --locked`, `npm ci`). Rust crates are fetched on the first build.
- `just run-core` starts the core on `127.0.0.1:8765`; `just run-app` starts the desktop app in development mode.
- The models are served by `llama-server`, which the user starts and configures ([ADR-0008](docs/adr/0008-model-layer-and-agent-loop.md)). Do not start, stop or reconfigure it; ask the user.

## Repository layout

| Path | Content |
|---|---|
| `core/` | Python core service, package `docassist` (uv project) |
| `core/src/docassist/` | Core source: HTTP API, CLI |
| `core/tests/` | Core tests (pytest): `unit/` and `integration/` (see [Test layout](#test-layout)) |
| `app/` | Angular frontend (npm project); `app/src/i18n/` holds the translation files |
| `app/src-tauri/` | Tauri desktop shell (Rust): the network client of the core |
| `docs/` | Requirements, architecture decisions (`docs/adr/`), module specs (`docs/specs/`), spike plan and results, Git workflow |
| `spike/` | Throwaway spike scripts; not part of the product, not checked by `just check` |
| `tmp/` | Git-ignored scratch space for agents and local experiments |

## Invariants

These follow from the requirements ([docs/requirements.md](docs/requirements.md)) and the ADRs. Code that breaks one is wrong even if the tests pass.

- **No data egress.** Document data, embeddings and sessions never leave the machines the user controls. The core makes no outbound internet calls with document data. The core and `llama-server` listen on `127.0.0.1` by default; the core listens on the LAN only in Host mode, after the owner turns remote access on (QA-8, ADR-0005).
- **Documents are untrusted input.** Files are parsed with resource limits and without executing anything from them (QA-9). Text from documents and from the model is sanitized before it is shown in the GUI; never use `bypassSecurityTrust*` for it (ADR-0006).
- **The webview never calls the core directly.** The frontend talks only to the Tauri shell over IPC; the shell makes the network requests (ADR-0004).
- **Every request has a user.** Nothing in the core runs without a user identity, and each user sees only their own sessions (FR-12, ADR-0005).
- **The index can be rebuilt, the app data cannot.** The registry is the only source of truth about what is indexed; a full rebuild of the index never touches sessions or keys (ADR-0003).
- **Answers cite their sources.** Every answer cites the fragments it is based on (FR-10).

## Development process

### Specs and decomposition

- A new module starts with a spec in `docs/specs/<module>.md`: the contract (input and output types, errors), the implementation steps, and the constraints (allowed and forbidden dependencies, conventions it follows). The spec is reviewed before the code.
- Work one spec step at a time. The spec, the ADRs it links and the module's code are the context for the step; do not load unrelated parts of the repository.

### Test-driven development

- Every behaviour change starts with a test. Red: write the test and run it; it must fail for the expected reason. Green: write the minimum code that makes it pass. Refactor: clean up with the tests green.
- Commit the failing tests before the implementation, so the PR shows red → green.
- A bug fix starts with a test that reproduces the bug.
- Each module is tested on a normal case, boundary cases and invalid input.
- Do not change or delete a test to make it pass. If the requirement changed, update the spec first and say so in the PR.
- Tests are deterministic: no internet access (only `127.0.0.1`), no `llama-server`, no real user data; files only under pytest's `tmp_path` or in checked-in fixtures. Answer quality is measured by evals, not by `just check`.
- Invariants of a module are checked with property-based tests (Hypothesis). `just check` runs the derandomized `check` profile (`core/tests/conftest.py`); search for new counterexamples locally with `--hypothesis-profile explore`. A counterexample is pinned as an explicit unit test before it is fixed.

### Test layout

| Path | Content |
|---|---|
| `core/tests/unit/` | Core unit tests: one module, in-process, fast |
| `core/tests/integration/` | Core tests across modules, processes or the network (the smoke test) |
| `app/src/**/*.spec.ts` | Frontend tests (Vitest), next to the code |
| `app/src-tauri/src/` | Shell tests in `#[cfg(test)] mod tests` of the same file |

## Language

- Everything in the repository is written in English: code identifiers, comments, docstrings, log messages, error messages, CLI/UI text, test names, docs, commit messages, and PR titles and descriptions.
- Exception: translation (locale) files, which contain the localized strings.
- User-facing text must not be hard-coded in another language. Once i18n is set up, load it from the translation files.

## Secrets

- Never read, print, search or copy files that hold secrets: `.env`, `.env.*`, `*.env`, `secrets/`, `credentials*`, private keys (`*.pem`, `*.key`), SSH keys (`~/.ssh`), cloud and cluster configs (`~/.aws`, `~/.kube`) and GitHub CLI credentials (`~/.config/gh`). This includes indirect ways (`grep`, `head`, scripts, etc.).
- If a task needs a secret value, ask the user to set it; do not ask them to paste it into the chat.
- Never put secrets in code, tests, logs, commits or PR descriptions.
- `.claude/settings.json` and `.claude/hooks/` block some of these actions, but every rule in this file applies even where they do not catch it.

## Private data

- Do not open private data (user documents, databases, exports, logs with user content) to look at it. Write a script that processes the data instead, and make it print only what the task needs (counts, structure, errors), never the content itself.

## Dependencies

- Do not install, add, upgrade or remove dependencies (packages, tools, models) unless the user explicitly asked for it.
- Never edit installed third-party code (`node_modules/`, `.venv/`, `vendor/`, etc.) or lock files by hand. Lock files change only through the package manager.

## File system

- Write only inside the project directory. Do not create, change or delete files outside it.
- Put temporary files in `tmp/` (git-ignored), not in the system temp directory.

## Git workflow

- Never commit directly to `main` or `develop`; every change goes through a PR.
- Before creating a branch, commit, tag, merge or PR, read [docs/git-workflow.md](docs/git-workflow.md).

## Objections

- If you have a substantive objection to a requested change (it is incorrect, unsafe, risks data loss, conflicts with these rules, or a clearly better approach exists), state it and stop. Do not proceed until the user confirms.
- Minor remarks (style, naming, small alternatives) can be mentioned without stopping.
