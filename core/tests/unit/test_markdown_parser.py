"""Markdown parser, per docs/specs/markdown-parser.md."""

import pytest

from docassist.adapters.parsing import parse_markdown
from docassist.domain.document import (
    Block,
    BlockKind,
    ParsedDocument,
    ParseError,
    UnsupportedEncodingError,
)


def parse(*lines: str) -> ParsedDocument:
    return parse_markdown("\n".join(lines).encode())


def paths(document: ParsedDocument) -> list[tuple[BlockKind, tuple[str, ...]]]:
    return [(block.kind, block.heading_path) for block in document.blocks]


EMPTY = ParsedDocument(title=None, blocks=(), front_matter=None)

SAMPLE = (
    "# Guide",
    "",
    "Intro paragraph",
    "continues here.",
    "",
    "## Install",
    "",
    "- first step",
    "- second step",
    "  - nested",
    "",
    "```sh",
    "pip install x",
    "```",
    "",
    "| a | b |",
    "|---|---|",
    "| 1 | 2 |",
    "",
    "> quoted",
    "> text",
    "",
    "<div>raw html</div>",
    "",
)


def test_parses_blocks_with_kinds_texts_paths_and_lines() -> None:
    guide = ("Guide",)
    install = ("Guide", "Install")

    assert parse(*SAMPLE) == ParsedDocument(
        title="Guide",
        blocks=(
            Block(BlockKind.HEADING, "# Guide", guide, 1, 1),
            Block(BlockKind.PARAGRAPH, "Intro paragraph\ncontinues here.", guide, 3, 4),
            Block(BlockKind.HEADING, "## Install", install, 6, 6),
            Block(BlockKind.LIST_ITEM, "- first step", install, 8, 8),
            Block(BlockKind.LIST_ITEM, "- second step\n  - nested", install, 9, 10),
            Block(BlockKind.CODE, "```sh\npip install x\n```", install, 12, 14),
            Block(BlockKind.TABLE, "| a | b |\n|---|---|\n| 1 | 2 |", install, 16, 18),
            Block(BlockKind.QUOTE, "> quoted\n> text", install, 20, 21),
        ),
        front_matter=None,
    )


def test_heading_closes_same_and_deeper_levels_and_allows_skipped_levels() -> None:
    document = parse("# A", "### C", "c", "## B", "b", "# D", "d")

    assert paths(document) == [
        (BlockKind.HEADING, ("A",)),
        (BlockKind.HEADING, ("A", "C")),
        (BlockKind.PARAGRAPH, ("A", "C")),
        (BlockKind.HEADING, ("A", "B")),
        (BlockKind.PARAGRAPH, ("A", "B")),
        (BlockKind.HEADING, ("D",)),
        (BlockKind.PARAGRAPH, ("D",)),
    ]


def test_setext_heading_is_a_heading_block() -> None:
    document = parse("Title", "=====", "", "text")

    assert document.blocks[0] == Block(BlockKind.HEADING, "Title\n=====", ("Title",), 1, 2)
    assert document.title == "Title"


def test_heading_path_uses_inline_text_of_the_heading() -> None:
    document = parse("#   Spaced *title*   ")

    assert document.blocks[0].heading_path == ("Spaced *title*",)


def test_content_before_the_first_heading_has_an_empty_path() -> None:
    document = parse("Preface", "", "# A", "body")

    assert paths(document) == [
        (BlockKind.PARAGRAPH, ()),
        (BlockKind.HEADING, ("A",)),
        (BlockKind.PARAGRAPH, ("A",)),
    ]


def test_empty_heading_closes_its_section_but_adds_nothing_to_the_path() -> None:
    document = parse("# A", "", "## Test", "", "text 1", "", "##", "", "text 2")

    assert paths(document) == [
        (BlockKind.HEADING, ("A",)),
        (BlockKind.HEADING, ("A", "Test")),
        (BlockKind.PARAGRAPH, ("A", "Test")),
        (BlockKind.HEADING, ("A",)),
        (BlockKind.PARAGRAPH, ("A",)),
    ]


def test_heading_with_only_spaces_adds_nothing_to_the_path() -> None:
    assert parse("## ").blocks == (Block(BlockKind.HEADING, "## ", (), 1, 1),)


@pytest.mark.parametrize(
    "lines",
    [("#",), ("#", "", "text"), ("# #", "", "text")],
    ids=["alone", "before-text", "closing-sequence"],
)
def test_empty_leading_level_1_heading_gives_no_title(lines: tuple[str, ...]) -> None:
    assert parse(*lines).title is None


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("    \u00a0",), Block(BlockKind.CODE, "    \u00a0", (), 1, 1)),
        (("a", "\u3000"), Block(BlockKind.PARAGRAPH, "a\n\u3000", (), 1, 2)),
    ],
    ids=["code-no-break-space", "paragraph-ideographic-space"],
)
def test_unicode_whitespace_is_content_not_a_blank_line(
    lines: tuple[str, ...], expected: Block
) -> None:
    assert parse(*lines).blocks == (expected,)


def test_loose_list_items_do_not_include_blank_lines() -> None:
    document = parse("- a", "", "- b", "")

    assert [(b.text, b.line_start, b.line_end) for b in document.blocks] == [
        ("- a", 1, 1),
        ("- b", 3, 3),
    ]


@pytest.mark.parametrize("data", [b"", b"   \n\n \t\n"], ids=["empty", "whitespace"])
def test_empty_input_gives_an_empty_document(data: bytes) -> None:
    assert parse_markdown(data) == EMPTY


@pytest.mark.parametrize(
    ("lines", "title"),
    [
        (("# T", "text", "## Sub"), "T"),
        (("---", "a: 1", "---", "", "# T"), "T"),
        (("## Only", "text"), None),
        (("Preface", "", "# T"), None),
        (("# One", "", "# Two"), None),
    ],
    ids=["single-leading", "after-front-matter", "no-level-1", "not-first", "several"],
)
def test_title_is_a_single_leading_level_1_heading(
    lines: tuple[str, ...], title: str | None
) -> None:
    assert parse(*lines).title == title


def test_front_matter_only() -> None:
    assert parse("---", "title: X", "---", "") == ParsedDocument(
        title=None, blocks=(), front_matter="title: X"
    )


def test_front_matter_is_returned_raw_and_counted_in_line_numbers() -> None:
    document = parse("---", "a: 1", "b: [x, y]", "---", "", "# H")

    assert document.front_matter == "a: 1\nb: [x, y]"
    assert document.blocks == (Block(BlockKind.HEADING, "# H", ("H",), 6, 6),)


def test_empty_front_matter_is_an_empty_string() -> None:
    assert parse("---", "---", "# H").front_matter == ""


def test_bom_is_ignored() -> None:
    data = "\n".join(SAMPLE).encode()

    assert parse_markdown(b"\xef\xbb\xbf" + data) == parse_markdown(data)


@pytest.mark.parametrize("newline", [b"\r\n", b"\r"])
def test_crlf_and_cr_line_endings_give_the_same_result(newline: bytes) -> None:
    data = "\n".join(SAMPLE).encode()

    assert parse_markdown(data.replace(b"\n", newline)) == parse_markdown(data)


@pytest.mark.parametrize(
    "data",
    [
        "# Привет, мир".encode("cp1251"),
        b"truncated \xe2\x82",
    ],
    ids=["cp1251", "truncated-utf8"],
)
def test_invalid_utf8_raises_unsupported_encoding(data: bytes) -> None:
    with pytest.raises(UnsupportedEncodingError):
        parse_markdown(data)


def test_unsupported_encoding_is_a_parse_error() -> None:
    assert issubclass(UnsupportedEncodingError, ParseError)


def test_same_input_gives_equal_results() -> None:
    data = "\n".join(SAMPLE).encode()

    assert parse_markdown(data) == parse_markdown(data)
