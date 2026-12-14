"""File sandbox: reads files inside one document location (docs/specs/file-sandbox.md)."""

from enum import StrEnum
from pathlib import Path


class DenyReason(StrEnum):
    OUTSIDE_ROOT = "outside_root"
    SENSITIVE_FILE = "sensitive_file"


class AccessDeniedError(Exception):
    def __init__(self, reason: DenyReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


class FileSandbox:
    def __init__(self, root: Path) -> None:
        self._root = root

    def read_bytes(self, path: Path | str) -> bytes:
        return (self._root / path).read_bytes()
