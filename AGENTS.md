# AGENTS.md

## Feedback loop

- Project commands live in the `justfile` (`just --list`).
- After making changes, run `just check`. A task is not done until it passes. It checks the core (ruff with security rules, import-linter layer contracts, pyright strict, pytest), the frontend (prettier, eslint with security rules, tsc, Vitest), the Tauri shell (cargo fmt, clippy, cargo test) and the git history for secrets (gitleaks).
- `just audit` checks the locked dependencies for known vulnerabilities (pip-audit, npm audit). It needs network and is not part of `just check`: run it after changing dependencies and before a release. CI also runs it weekly (`.github/workflows/audit.yml`).
- CI (`.github/workflows/ci.yml`) runs `just setup` and `just check` on Windows and Linux for every PR into `develop` and `main`.
- When adding tools (linter, tests, etc.), wire them into the matching recipe without renaming it.

## Environment

- Prerequisites: [uv](https://docs.astral.sh/uv/), Node.js 24 with npm, Rust (rustup, with clippy and rustfmt), [just](https://just.systems/), [gitleaks](https://github.com/gitleaks/gitleaks) (on Windows: `winget install Gitleaks.Gitleaks`). On Windows, Tauri also needs the Visual Studio C++ Build Tools.
- `just setup` installs the dependencies from the lock files (`uv sync --locked`, `npm ci`). Rust crates are fetched on the first build.
- `just run-core` starts the core on `127.0.0.1:8765`; `just run-app` starts the desktop app in development mode.
- Settings of the core are `DOCASSIST_*` environment variables, listed with placeholders in `core/.env.example`. For local values the user copies it to `core/.env` (git-ignored); agents do not read or write `core/.env`.
- The models are served by `llama-server`, which the user starts and configures ([ADR-0008](docs/adr/0008-model-layer-and-agent-loop.md)). Do not start, stop or reconfigure it; ask the user.

## Repository layout

| Path | Content |
|---|---|
| `core/` | Python core service, package `docassist` (uv project) |
| `core/src/docassist/` | Core source in layers ([ADR-0009](docs/adr/0009-architecture-and-ai-boundary.md)): `domain/` (model, ports; standard library only), `adapters/` (parsers, file sandbox), `api.py` and `config.py`, `cli.py` |
| `core/tests/` | Core tests (pytest): `unit/` and `integration/` (see [Test layout](#test-layout)) |
| `app/` | Angular frontend (npm project); `app/src/i18n/` holds the translation files |
| `app/src-tauri/` | Tauri desktop shell (Rust): the network client of the core |
| `docs/` | Requirements, architecture decisions (`docs/adr/`), module specs (`docs/specs/`), threat model (`docs/security/`), spike plan and results, Git workflow |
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

## Architecture and security

- Decisions are recorded in [docs/adr/](docs/adr/); read the ADRs that a change touches. Do not propose an alternative an ADR rejected unless the user asks to revisit it.
- The core's layers and the port to the chat model: [ADR-0009](docs/adr/0009-architecture-and-ai-boundary.md). `import-linter` checks them (contracts in `core/pyproject.toml`). Never weaken a contract to make a change pass; if the layers must change, update the ADR first.
- Threats, trust boundaries and their mitigations: [docs/security/threat-model.md](docs/security/threat-model.md). A change that adds an input, an output channel or a tool for the model updates it.
- Files in document locations are read only through the file sandbox (`docassist.adapters.files`, [spec](docs/specs/file-sandbox.md)).
- Forbidden in code: `shell=True`, `eval` and `exec`, `pickle`, `marshal` or `shelve` on data from outside, `yaml.load` (use `yaml.safe_load`), `new Function`, and string arguments to `setTimeout` or `setInterval`.
- Do not silence security checks. A suppression of a security rule (`# noqa: S…`, `eslint-disable`, `# pyright: ignore`) is limited to one line and has a comment with the reason. Never add a security rule to a file-wide or project-wide ignore list; the one exception is `S101` (`assert`) in tests.
- Do not swallow security errors: no `except: pass` and no broad `except` with a fallback around a check. An `AccessDeniedError` or a validation error propagates or becomes a visible error.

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

- Never read, print, search or copy files that hold secrets: `.env`, `.env.*`, `*.env`, `secrets/`, `credentials*`, private keys (`*.pem`, `*.key`), SSH keys (`~/.ssh`), cloud and cluster configs (`~/.aws`, `~/.kube`) and GitHub CLI credentials (`~/.config/gh`). This includes indirect ways (`grep`, `head`, scripts, etc.). The exception is `.env.example`, which holds only placeholders.
- If a task needs a secret value, ask the user to set it; do not ask them to paste it into the chat.
- Never put secrets in code, tests, logs, commits or PR descriptions. Tests use obviously fake values.
- Secrets in settings are `SecretStr`, so they are masked in `repr`, dumps and logs, and settings hide their input in validation errors (`core/src/docassist/config.py`). Call `get_secret_value()` only where the secret is sent to its service.
- `.claude/settings.json` and `.claude/hooks/` block some of these actions, but every rule in this file applies even where they do not catch it.

## Private data

- Do not open private data (user documents, databases, exports, logs with user content) to look at it. Write a script that processes the data instead, and make it print only what the task needs (counts, structure, errors), never the content itself.

## Dependencies

- Do not install, add, upgrade or remove dependencies (packages, tools, models) unless the user explicitly asked for it.
- Before proposing a package, check that it exists in the official registry under exactly that name, who publishes it, and that it is maintained and widely used. Package names that a model invents can be registered by attackers (slopsquatting).
- After any change to dependencies, run `just audit`.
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
