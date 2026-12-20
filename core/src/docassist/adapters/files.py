"""File sandbox: reads files inside one document location (docs/specs/file-sandbox.md)."""

from collections.abc import Collection
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import Path

# Names of files that hold secrets; matched case-insensitively.
SENSITIVE_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    "*.kdbx",
)


class DenyReason(StrEnum):
    OUTSIDE_ROOT = "outside_root"
    SENSITIVE_FILE = "sensitive_file"


class AccessDeniedError(Exception):
    def __init__(self, reason: DenyReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class FileSandbox:
    def __init__(self, root: Path) -> None:
        resolved = root.resolve(strict=True)
        if not resolved.is_dir():
            raise NotADirectoryError(f"not a directory: {root}")
        self._root = resolved

    def read_bytes(self, path: Path | str) -> bytes:
        # Resolve first: `..` and links are followed before any check.
        target = (self._root / path).resolve()
        if not target.is_relative_to(self._root):
            raise AccessDeniedError(DenyReason.OUTSIDE_ROOT)
        name = target.name.lower()
        if any(fnmatchcase(name, pattern) for pattern in SENSITIVE_NAMES):
            raise AccessDeniedError(DenyReason.SENSITIVE_FILE)
        return target.read_bytes()

    def list_files(self, folder: Path | str = "", *, suffixes: Collection[str]) -> list[str]:
        raise NotImplementedError
