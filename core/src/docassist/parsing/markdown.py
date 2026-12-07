"""Markdown parser (docs/specs/markdown-parser.md)."""

from markdown_it import MarkdownIt
from mdit_py_plugins.front_matter import front_matter_plugin

from docassist.parsing.document import (
    Block,
    BlockKind,
    ParsedDocument,
    UnsupportedEncodingError,
)

_MARKDOWN = MarkdownIt("commonmark").enable("table").use(front_matter_plugin)

_TOP_LEVEL_KINDS = {
    "heading_open": BlockKind.HEADING,
    "paragraph_open": BlockKind.PARAGRAPH,
    "fence": BlockKind.CODE,
    "code_block": BlockKind.CODE,
    "table_open": BlockKind.TABLE,
    "blockquote_open": BlockKind.QUOTE,
}


def parse_markdown(data: bytes) -> ParsedDocument:
    text = _decode(data)
    lines = text.split("\n")
    tokens = _MARKDOWN.parse(text)

    blocks: list[Block] = []
    open_headings: list[tuple[int, str]] = []
    level_1_headings = 0
    first_block_is_level_1 = False
    front_matter: str | None = None

    for index, token in enumerate(tokens):
        if token.type == "front_matter":
            front_matter = token.content
            continue
        if token.level == 0:
            kind = _TOP_LEVEL_KINDS.get(token.type)
        elif token.level == 1 and token.type == "list_item_open":
            kind = BlockKind.LIST_ITEM
        else:
            kind = None
        if kind is None or token.map is None:
            continue

        if kind is BlockKind.HEADING:
            level = int(token.tag[1:])
            open_headings = [h for h in open_headings if h[0] < level]
            open_headings.append((level, tokens[index + 1].content))
            if level == 1:
                level_1_headings += 1
                first_block_is_level_1 = first_block_is_level_1 or not blocks

        start, end = _trim_blank_lines(lines, *token.map)
        blocks.append(
            Block(
                kind=kind,
                text="\n".join(lines[start:end]),
                heading_path=tuple(heading for _, heading in open_headings),
                line_start=start + 1,
                line_end=end,
            )
        )

    title = blocks[0].heading_path[0] if first_block_is_level_1 and level_1_headings == 1 else None
    return ParsedDocument(title=title, blocks=tuple(blocks), front_matter=front_matter)


def _decode(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise UnsupportedEncodingError("the file is not valid UTF-8") from error
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _trim_blank_lines(lines: list[str], start: int, end: int) -> tuple[int, int]:
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return start, end
