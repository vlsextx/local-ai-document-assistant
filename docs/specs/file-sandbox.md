# Spec: File sandbox

The guardrail for file access ([threat model](../security/threat-model.md), QA-9). Every read of a document file goes through a sandbox bound to one document location (FR-2). It refuses paths that lead outside the location (`../`, absolute paths, symbolic links that point outside) and files that hold secrets, so neither a crafted path nor a stray key file in a document folder reaches the parser, the index or the model.

## Scope

In scope:

- Reading the bytes of one file inside one document location.
- Listing the files of one folder inside the location, for the first agent tools ([agent loop spec](agent-loop.md)).
- Refusing paths that resolve outside the location, after `..` and symbolic links are followed.
- Refusing files that hold secrets by their name, also inside the location.

Out of scope (other modules, later):

- Exclusions (FR-7), size and time limits (QA-9), change detection: the scanner and the parsing workers.
- Several locations: one sandbox per location; the caller picks it.

## Contract

Module `docassist.adapters.files` (layers: [ADR-0009](../adr/0009-architecture-and-ai-boundary.md)).

```python
class DenyReason(StrEnum):
    OUTSIDE_ROOT = "outside_root"
    SENSITIVE_FILE = "sensitive_file"


class AccessDeniedError(Exception):
    reason: DenyReason            # str(error) is the reason; the path is not in the message


class FileSandbox:
    def __init__(self, root: Path) -> None: ...   # root must be an existing directory
    def read_bytes(self, path: Path | str) -> bytes: ...
    def list_files(self, folder: Path | str = "", *, suffixes: Collection[str]) -> list[str]: ...
```

### Rules

1. The root is resolved once, when the sandbox is made: `root.resolve(strict=True)`. A missing root raises `FileNotFoundError`; a root that is not a directory raises `NotADirectoryError`.
2. A relative `path` is taken relative to the root; an absolute `path` is taken as it is.
3. The path is resolved (`Path.resolve()`, following `..` and symbolic links) **before** anything else is checked. If the result is not inside the root (`is_relative_to`), the read raises `AccessDeniedError(OUTSIDE_ROOT)`, whether the target exists or not, so the sandbox does not tell which files exist outside.
4. If the name of the resolved file matches the deny list, case-insensitively, the read raises `AccessDeniedError(SENSITIVE_FILE)`. The deny list is a constant: `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_dsa*`, `id_ecdsa*`, `id_ed25519*`, `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `*.kdbx`.
5. Otherwise the file is read. Errors of the operating system (`FileNotFoundError`, `IsADirectoryError`, `PermissionError`) propagate unchanged.
6. `list_files` resolves `folder` by rules 2 and 3 (`OUTSIDE_ROOT` if it leaves the root; `NotADirectoryError` if it is not a folder) and walks it without following symbolic links or junctions to folders. It returns the paths relative to the root, with `/`, sorted, of the files whose suffix (case-insensitive) is in `suffixes`, leaving out files that rule 3 or rule 4 would refuse (a link to a file outside the root, a sensitive name). It reads no file content.

### Known limits

- **Time of check to time of use.** A symbolic link inside the root can be swapped between the check and the read. The locations belong to the user who runs the core, so this needs write access to the user's own folders; `O_NOFOLLOW`-style protection is not portable to Windows and is not used.
- Only the file name is matched against the deny list, not its content.

## Constraints

- **Dependencies:** standard library only.
- No logging of paths or content.
- Pyright strict and ruff pass without suppressions in the new code.

## Implementation steps

1. This spec.
2. Failing tests in `core/tests/unit/test_file_sandbox.py` against a naive sandbox that reads any path (red: the attacks succeed).
3. The checks of [Rules](#rules) (green).
4. `list_files` (rule 6): failing tests (red), then the listing (green).

## Tests

Files only under pytest's `tmp_path`: a root and a sibling folder outside it with its own `.env`.

- Normal: a file in the root and in a subfolder, by relative and by absolute path; `..` that stays inside the root.
- Attacks (negative): `../outside/.env`; `../.env` that does not exist (still `OUTSIDE_ROOT`, not `FileNotFoundError`); the absolute path of the outside file; a system file (`/etc/passwd`, `C:\Windows\win.ini`); a symbolic link inside the root that points to the outside file or folder (skipped where the OS does not allow creating symbolic links).
- Secrets inside the root: `.env`, `.ENV`, `.env.local`, `server.pem`, `tls.key`, `id_rsa`, `id_ed25519.pub`, `.netrc`, `.git-credentials`, `.npmrc`, `.pypirc`, `passwords.kdbx`, and a harmless-named symbolic link to a `.env` inside the root.
- Invalid input: missing root, a file as the root, a missing file inside the root, a folder instead of a file.
- Listing: files of the root and of a subfolder, sorted, with `/`; suffix filter, also upper-case `.MD`; sensitive names and links to files outside left out; a link or junction to a folder outside not followed; `folder` `..` → `OUTSIDE_ROOT`; `folder` that is a file → `NotADirectoryError`; an empty folder → `[]`.
- Property (Hypothesis): for any relative path made of `..`, `.`, and names of folders and files of the test tree, a read either returns the content of a file inside the root or raises; it never returns the content of the outside file, and every path whose normalized form leaves the root raises `AccessDeniedError(OUTSIDE_ROOT)`.
