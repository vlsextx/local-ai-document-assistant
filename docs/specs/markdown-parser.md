# Spec: Markdown parser

Part of the deterministic parsing layer ([ADR-0007](../adr/0007-parsing-and-chunking.md), FR-1, FR-10). It turns the bytes of a Markdown file into a list of blocks with their heading path and source line range, so the chunker can split by structure and every citation can name the heading path and the lines.

## Scope

In scope:

- Decoding: UTF-8 with or without BOM; CRLF and CR line endings.
- Block structure: headings, paragraphs, top-level list items, code blocks, tables, block quotes.
- Heading path and document title.
- YAML front matter is recognized, not indexed as body text, and returned as raw text.

Out of scope (other modules, later):

- Interpreting front matter (YAML parsing, metadata fields): a separate module, planned as a future requirement.

- Reading files, size and time limits, worker processes (QA-9): the caller passes bytes, the parsing worker enforces the limits.
- Text normalization (NFC, whitespace, hyphenation) and chunking: separate steps of ADR-0007.
- Legacy encodings (FR-F4), PDF.

## Contract

Function `parse_markdown` in `docassist.adapters.parsing`; the types in `docassist.domain.document` are shared with the future PDF parsers (layers: [ADR-0009](../adr/0009-architecture-and-ai-boundary.md)).

```python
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
    text: str                       # exact source text of the block, lines joined with "\n"
    heading_path: tuple[str, ...]   # texts of the enclosing headings, outermost first
    line_start: int                 # 1-based, inclusive
    line_end: int                   # 1-based, inclusive


@dataclass(frozen=True)
class ParsedDocument:
    title: str | None
    blocks: tuple[Block, ...]       # in source order
    front_matter: str | None        # raw front matter text, None if the file has none


class ParseError(Exception): ...
class UnsupportedEncodingError(ParseError): ...


def parse_markdown(data: bytes) -> ParsedDocument: ...
```

### Rules

- **Input:** the raw bytes of the file.
- **Encoding:** UTF-8, an optional BOM is removed. Bytes that are not valid UTF-8 raise `UnsupportedEncodingError`; the indexer turns it into an indexing note (FR-6). Line endings are normalized to `\n` before parsing.
- **Line numbers** refer to the original file (front matter and BOM included), 1-based. A block's range covers its source lines without leading or trailing blank lines (CommonMark: a blank line holds only spaces and tabs; other Unicode whitespace is content). `text` is exactly those lines, so a citation span can be checked against the file.
- **Block kinds:**
  - `heading`: ATX (`#`) and setext (`===`) headings;
  - `paragraph`;
  - `list_item`: each top-level list item with everything nested in it (one block per item, so a long list can be split);
  - `code`: fenced and indented code;
  - `table`: GFM tables, kept as Markdown (ADR-0007);
  - `quote`: a top-level block quote with everything nested in it.
  - Raw HTML blocks are skipped: they are markup, not text (ADR-0007 removes markup comments too).
- **Heading path:** the inline text of the enclosing headings, outermost first. A heading closes every open heading of the same or a deeper level. Skipped levels are allowed (`# A` then `### C` gives `("A", "C")`). A heading block's own path ends with its own text. Blocks before the first heading have an empty path.
  - An empty heading (`#`, `## ##`; the inline text is empty after CommonMark trimming) still closes the open headings of the same or a deeper level and is still a `heading` block, since its lines are in the file, but it adds nothing to the path: no path element is ever empty. A heading made only of invisible characters (for example `\u200B`) is not empty; invisible characters are for text normalization.
- **Title:** the text of the level-1 heading if it is the first block of the document (front matter does not count) and the only level-1 heading; otherwise `None`, and the caller falls back to the file name. An empty level-1 heading counts as a level-1 heading but never gives a title, so the title is `None` or a non-empty string. A document with several level-1 headings uses them as chapters, not as a title (the markdownlint conventions MD025 and MD041).
- **Front matter:** a YAML block delimited by `---` at the very start of the file produces no block. Its content, without the delimiter lines, is returned as `front_matter` unparsed (no YAML dependency); an empty front matter gives `""`.
- **Empty input** (empty or whitespace only) is valid: no blocks, no title, no front matter.
- **Deterministic:** the same bytes always give an equal `ParsedDocument`. No dependence on time, environment, locale or randomness.

## Constraints

- **Dependencies:** standard library, `markdown-it-py` (CommonMark, with the `table` rule enabled) and `mdit-py-plugins` (front matter). Both MIT, chosen in ADR-0007. No other new dependencies; in particular no YAML parser and no `linkify-it-py`.
- `docassist.adapters.parsing` does not import the web layer (`fastapi`, `pydantic`, `uvicorn`) and does no I/O: no file system, no network, no logging of document content.
- Documents are untrusted input: nothing from them is executed or rendered; HTML is never produced.
- Immutable results: frozen dataclasses and tuples.
- Pyright strict and ruff pass without suppressions in the new code.

## Implementation steps

1. Contract: types and errors in `docassist/domain/document.py`, `parse_markdown` stub.
2. Failing tests in `core/tests/unit/test_markdown_parser.py` (red).
3. Decoding: BOM, invalid UTF-8, line endings.
4. Blocks with line ranges from the `markdown-it-py` token stream; front matter returned raw; HTML skipped.
5. Heading path and title.
6. Property-based tests (Hypothesis) of the invariants in [Properties](#properties); a counterexample they find is pinned as an explicit unit test before it is fixed.

## Tests

| Case | Kind | Expected |
|---|---|---|
| Document with headings, paragraph, list, code, table, quote | normal | Blocks of the right kinds, texts, paths and line ranges in source order; title from the `#` |
| Skipped heading levels, a second `#` heading | normal | Paths follow the rule above |
| Content before the first heading | boundary | Empty heading path; the heading and the blocks after it get their path |
| Empty heading (`#`, `##` with only spaces or closing `#`) inside a section | boundary | A `heading` block; it closes the same and deeper levels; nothing is added to the path |
| Title: single `#` first; after front matter | normal | Title is that heading |
| Title: no `#`; `#` after other content; several `#` | boundary | Title `None` |
| Title: an empty `#` first, alone or followed by content | boundary | Title `None` |
| Empty and whitespace-only input | boundary | No blocks, title `None` |
| Front matter only, and front matter before content | boundary | No block for it; its raw text in `front_matter`; line numbers of the content count the front matter lines |
| No front matter | boundary | `front_matter` is `None` |
| BOM; CRLF line endings | boundary | Same result as plain UTF-8 with `\n` |
| Bytes that are not valid UTF-8 (for example cp1251 text) | invalid | `UnsupportedEncodingError` |
| Same input parsed twice | determinism | Equal results |

## Properties

Checked with Hypothesis on generated documents: lines of headings (including empty ones), paragraphs, list items, code fences, tables, quotes, blank lines and front matter, with text that includes multi-code-point emoji, zero-width characters, NUL and Unicode line separators.

| Property | Statement |
|---|---|
| Citation roundtrip | For every block, `text` equals the source lines `line_start..line_end` of the file, joined with `\n`; `1 <= line_start <= line_end <= ` the number of lines; blocks are in source order and do not overlap; the first and the last line of a block are not blank |
| Encoding invariance | A BOM and CRLF or CR line endings give the same result as plain UTF-8 with `\n` |
| Title and path | `title` is `None` or a non-empty string equal to the first element of the first block's path; no path element is empty; a path has at most six elements, one per heading level |
| Robustness | Any valid UTF-8 input parses without an exception; any bytes either parse or raise `UnsupportedEncodingError` |

`just check` runs them with the `check` profile: derandomized (the same examples on every run) and 200 examples per property. The `explore` profile (`uv run pytest --hypothesis-profile explore`) uses random examples and 2,000 per property, to search for new counterexamples locally.
