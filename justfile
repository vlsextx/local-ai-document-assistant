# Feedback loop.
# Contract: `just check` is the single "is everything OK" command.
# Change the recipe bodies, not their names.

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# Python core (ADR-0002); commands run in its project directory
core := "uv run --directory core"

# List available recipes
default:
    @{{just_executable()}} --list

# Run everything: format check, lint, typecheck, tests
check: fmt-check lint typecheck test

# Format the code
fmt:
    {{core}} ruff format

# Check formatting without modifying files
fmt-check:
    {{core}} ruff format --check

# Static analysis
lint:
    {{core}} ruff check

# Type checking
typecheck:
    {{core}} pyright

# Run tests
test:
    {{core}} pytest
