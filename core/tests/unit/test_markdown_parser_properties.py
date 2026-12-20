"""Property-based tests of the Markdown parser, per docs/specs/markdown-parser.md (Properties)."""

import codecs

import pytest
from hypothesis import given
from hypothesis import strategies as st

from docassist.adapters.parsing import parse_markdown
from docassist.domain.document import UnsupportedEncodingError

# Characters that are easy to get wrong: a multi-code-point emoji, zero-width and
# non-breaking spaces, NUL, Unicode line and paragraph separators, NEL, form feed,
# ideographic space.
FAMILY_EMOJI = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
TRICKY = [FAMILY_EMOJI, "\u200b", "\u00a0", "\x00", "\u2028", "\u2029", "\x85", "\x0c", "\u3000"]

inline_text = st.lists(
    st.one_of(
        st.characters(codec="utf-8", exclude_characters="\n\r"),
        st.sampled_from(TRICKY),
    ),
    max_size=8,
).map("".join)


def atx_heading(level: int, text: str) -> str:
    return "#" * level + " " + text


def prefixed(prefix: str) -> st.SearchStrategy[str]:
    return inline_text.map(lambda text: prefix + text)


def with_front_matter(head: str, lines: list[str]) -> str:
    return head + "\n".join(lines)


def front_matter_block(lines: list[str]) -> str:
    return "\n".join(["---", *lines, "---", ""])


line = st.one_of(
    st.builds(atx_heading, st.integers(1, 6), inline_text),
    st.sampled_from(["#", "## ##", "===", "---", "```", "| a | b |", "|---|---|", "", "   "]),
    st.sampled_from(["- ", "  - ", "1. ", "> ", "    ", ""]).flatmap(prefixed),
)

front_matter = st.one_of(st.just(""), st.lists(inline_text, max_size=3).map(front_matter_block))

document = st.builds(with_front_matter, front_matter, st.lists(line))


@given(document)
def test_block_text_is_the_cited_source_lines(text: str) -> None:
    lines = text.split("\n")
    previous_end = 0

    for block in parse_markdown(text.encode()).blocks:
        assert previous_end < block.line_start <= block.line_end <= len(lines)
        assert block.text == "\n".join(lines[block.line_start - 1 : block.line_end])
        assert lines[block.line_start - 1].strip(" \t")
        assert lines[block.line_end - 1].strip(" \t")
        previous_end = block.line_end


@given(document, st.booleans(), st.sampled_from(["\n", "\r\n", "\r"]))
def test_bom_and_line_endings_do_not_change_the_result(text: str, bom: bool, newline: str) -> None:
    variant = (codecs.BOM_UTF8 if bom else b"") + text.replace("\n", newline).encode()

    assert parse_markdown(variant) == parse_markdown(text.encode())


@given(document)
def test_title_and_heading_path_elements_are_never_empty(text: str) -> None:
    parsed = parse_markdown(text.encode())

    if parsed.title is not None:
        assert parsed.title
        assert parsed.title == parsed.blocks[0].heading_path[0]
    for block in parsed.blocks:
        assert all(block.heading_path)
        assert len(block.heading_path) <= 6


@given(st.text(st.characters(codec="utf-8")))
def test_any_valid_utf8_parses(text: str) -> None:
    parse_markdown(text.encode())


@given(st.binary())
def test_any_bytes_parse_or_raise_unsupported_encoding(data: bytes) -> None:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        with pytest.raises(UnsupportedEncodingError):
            parse_markdown(data)
    else:
        parse_markdown(data)
