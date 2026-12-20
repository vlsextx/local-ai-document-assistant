"""File sandbox: reads files inside one document location (docs/specs/file-sandbox.md)."""

import os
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
        if _is_sensitive(target.name):
            raise AccessDeniedError(DenyReason.SENSITIVE_FILE)
        return target.read_bytes()

    def list_files(self, folder: Path | str = "", *, suffixes: Collection[str]) -> list[str]:
        """Files under `folder` with one of `suffixes`, as sorted paths relative to the root."""
        start = (self._root / folder).resolve()
        if not start.is_relative_to(self._root):
            raise AccessDeniedError(DenyReason.OUTSIDE_ROOT)
        if not start.is_dir():
            raise NotADirectoryError(f"not a directory: {folder}")
        wanted = {suffix.lower() for suffix in suffixes}
        found: list[str] = []
        pending = [start]
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    # Links and junctions to folders are not walked: they may lead outside or loop.
                    if entry.is_symlink() or entry.is_junction():
                        if not entry.is_file():
                            continue
                    elif entry.is_dir():
                        pending.append(Path(entry.path))
                        continue
                    path = Path(entry.path)
                    if path.suffix.lower() in wanted and self._may_read(path):
                        found.append(path.relative_to(self._root).as_posix())
        return sorted(found)

    def _may_read(self, path: Path) -> bool:
        """Whether `read_bytes` would read the file (rules 3 and 4)."""
        target = path.resolve()
        return target.is_relative_to(self._root) and not _is_sensitive(target.name)


def _is_sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatchcase(lowered, pattern) for pattern in SENSITIVE_NAMES)
