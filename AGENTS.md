# AGENTS.md

## Feedback loop

- Project commands live in the `justfile` (`just --list`).
- After making changes, run `just check`. A task is not done until it passes.
- The stack is not chosen yet, so recipes are stubs. When adding tools (linter, tests, etc.), wire them into the matching recipe without renaming it.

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
