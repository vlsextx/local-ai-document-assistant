# ADR-0002: Python version and tooling

- Status: accepted
- Date: 2026-12-01

## Context

The core is written in Python ([ADR-0001](0001-core-language.md)). The `justfile` defines a fixed set of recipes (`fmt`, `fmt-check`, `lint`, `typecheck`, `test`, and `check` that runs them all), and each recipe needs a tool behind it. The tools must work the same on Windows, Linux and macOS (C-4). Users install the core from source, so the setup must be short enough to describe in step-by-step instructions. ADR-0001 also asks for strict static type checking.

## Decision

| Purpose | Tool |
|---|---|
| Python version, virtual environment, dependencies, lock file | **uv** |
| Python version | **3.14** |
| Formatting | **ruff** (`ruff format`) |
| Linting | **ruff** (`ruff check`) |
| Type checking | **pyright**, strict mode |
| Tests | **pytest** (+ pytest-asyncio for async code) |

The `justfile` recipes map to the tools as follows. Commands run through `uv run`, so they use the project environment.

| Recipe | Command |
|---|---|
| `fmt` | `uv run ruff format` |
| `fmt-check` | `uv run ruff format --check` |
| `lint` | `uv run ruff check` |
| `typecheck` | `uv run pyright` |
| `test` | `uv run pytest` |

The Python project lives in `core/` (package and command `docassist`), so the recipes run these commands with `uv run --directory core`.

### Why

- **uv** installs both Python and the dependencies, keeps a cross-platform lock file (`uv.lock`), and works the same on all target OSes. Installing from source becomes: install uv, clone, `uv sync`. Alternatives: Poetry (slower, does not manage Python itself), pip + venv (no lock file, more manual steps).
- **Python 3.14** is the version already installed on the development machine and the current stable release. Fallback: 3.13 (see Consequences).
- **ruff** replaces a formatter and several linters with one fast tool. Alternative: black + flake8/pylint.
- **pyright** infers types more precisely than mypy and uses the same engine as Pylance in VS Code, so the editor and `just check` report the same errors. Alternatives: mypy (the reference checker, installs without Node), ty (in preview, too early for a 5-week project).
- **pytest** is the standard test framework for Python.

## Consequences

- **uv is a prerequisite** for development and for installing from source. The README installation section lists it first.
- **pyright needs Node.js.** It is installed as a dev dependency from PyPI (the `pyright` package), which downloads Node.js on first run if it is missing. Node.js is needed only for development, not to run the core. The TypeScript frontend (C-2) needs Node.js anyway, so this adds little.
- **Python 3.14 is confirmed on Windows** (spike S1): all key dependencies install from wheels. Linux is confirmed in CI; there, PyTorch (a Docling dependency) must come from the CPU-only index, because the PyPI wheels for Linux include CUDA and are several times bigger. If a dependency is missing on Linux, the project moves to 3.13. The version is pinned in `pyproject.toml` (`requires-python`) and `.python-version`.
- **Strict typing has a cost.** Libraries without type hints need stubs or narrow, documented `# pyright: ignore` comments at the boundary.
