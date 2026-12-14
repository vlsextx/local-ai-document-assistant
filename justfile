# Feedback loop.
# Contract: `just check` is the single "is everything OK" command.
# Change the recipe bodies, not their names.

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# Python core (ADR-0002); commands run in its project directory
core := "uv run --directory core"

# Angular frontend (ADR-0006); npm scripts in app/package.json.
# npm.cmd on Windows: PowerShell's execution policy may block npm.ps1.
npm := if os_family() == "windows" { "npm.cmd" } else { "npm" }
app := npm + " --prefix app run"

# Tauri shell (Rust)
shell := "--manifest-path app/src-tauri/Cargo.toml"

# List available recipes
default:
    @{{just_executable()}} --list

# Install the project dependencies from the lock files
setup:
    uv sync --locked --directory core
    {{npm}} ci --prefix app

# Run the core on 127.0.0.1:8765
run-core:
    {{core}} docassist

# Run the desktop app in development mode (start the core first)
run-app:
    {{app}} tauri dev

# Run everything: format check, lint, typecheck, tests
check: fmt-check lint typecheck test

# Format the code
fmt:
    {{core}} ruff format
    {{app}} fmt
    cargo fmt {{shell}}

# Check formatting without modifying files
fmt-check:
    {{core}} ruff format --check
    {{app}} fmt:check
    cargo fmt {{shell}} --check

# Static analysis, security rules, layer boundaries (ADR-0009), secrets in the git history
lint:
    {{core}} ruff check
    {{core}} lint-imports
    {{app}} lint
    cargo clippy {{shell}} --all-targets -- -D warnings
    gitleaks git --no-banner --redact

# Type checking
typecheck:
    {{core}} pyright
    {{app}} typecheck

# Run tests
test:
    {{core}} pytest
    {{app}} test
    cargo test {{shell}}

# Needs network, so it is not part of `check`: run it after changing dependencies
# and before a release (docs/git-workflow.md).
# Check the locked dependencies for known vulnerabilities
audit:
    {{core}} pip-audit --skip-editable
    {{npm}} audit --prefix app
