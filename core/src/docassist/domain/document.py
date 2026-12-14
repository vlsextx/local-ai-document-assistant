"""Parsed document model shared by the parsers (ADR-0007)."""

from dataclasses import dataclass
from enum import StrEnum


class BlockKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    CODE = "code"
    TABLE = "table"
    QUOTE = "quote"


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    text: str
    heading_path: tuple[str, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class ParsedDocument:
    title: str | None
    blocks: tuple[Block, ...]
    front_matter: str | None


class ParseError(Exception):
    """The file cannot be parsed and is not indexed."""


class UnsupportedEncodingError(ParseError):
    """The file is not valid UTF-8."""
