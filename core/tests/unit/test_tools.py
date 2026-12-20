"""Read-only agent tools (docs/specs/agent-loop.md, Tools and rules 1-2)."""

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from docassist.adapters.files import FileSandbox
from docassist.adapters.tools import ListDocumentsTool, ReadDocumentTool
from docassist.domain.agent import Passage, SourceRef, ToolError, ToolOutput

GUIDE = b"# Pump\n\nIntro text.\n\n## Warranty\n\n24 months.\n\n## Service\n\nOnce a year.\n"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """`tmp_path/root` is the location; `tmp_path/outside` holds a file outside it."""
    root = tmp_path / "root"
    (root / "notes").mkdir(parents=True)
    (root / "guide.md").write_bytes(GUIDE)
    (root / "notes" / "a.md").write_bytes(b"a")
    (root / "notes" / "b.md").write_bytes(b"b")
    (root / "id_rsa.md").write_bytes(b"secret")
    (root / "latin1.md").write_bytes("caf\N{LATIN SMALL LETTER E WITH ACUTE}".encode("latin-1"))
    (root / "empty").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.md").write_bytes(b"outside")
    return root


def args(**fields: object) -> str:
    return json.dumps(fields)


async def listed(root: Path, arguments: str) -> ToolOutput:
    return await ListDocumentsTool(FileSandbox(root)).run(arguments)


async def read(root: Path, arguments: str) -> ToolOutput:
    return await ReadDocumentTool(FileSandbox(root)).run(arguments)


async def list_error(root: Path, arguments: str) -> ToolError:
    with pytest.raises(ToolError) as excinfo:
        await listed(root, arguments)
    return excinfo.value


async def read_error(root: Path, arguments: str) -> ToolError:
    with pytest.raises(ToolError) as excinfo:
        await read(root, arguments)
    return excinfo.value


def passage(heading_path: tuple[str, ...], line: int, text: str) -> Passage:
    return Passage(SourceRef("guide.md", heading_path, line, line), text)


ALL_BLOCKS = (
    passage(("Pump",), 1, "# Pump"),
    passage(("Pump",), 3, "Intro text."),
    passage(("Pump", "Warranty"), 5, "## Warranty"),
    passage(("Pump", "Warranty"), 7, "24 months."),
    passage(("Pump", "Service"), 9, "## Service"),
    passage(("Pump", "Service"), 11, "Once a year."),
)


# Specs


def properties(schema: Mapping[str, object]) -> set[str]:
    return set(cast(Mapping[str, object], schema["properties"]))


def test_list_documents_spec(root: Path) -> None:
    spec = ListDocumentsTool(FileSandbox(root)).spec

    assert spec.name == "list_documents"
    assert spec.description
    assert properties(spec.parameters) == {"folder", "limit"}


def test_read_document_spec(root: Path) -> None:
    spec = ReadDocumentTool(FileSandbox(root)).spec

    assert spec.name == "read_document"
    assert spec.description
    assert properties(spec.parameters) == {"path", "heading", "max_blocks"}
    assert spec.parameters["required"] == ["path"]


# list_documents


async def test_lists_the_markdown_files_of_the_location(root: Path) -> None:
    output = await listed(root, args())

    assert output == ToolOutput(text="guide.md\nlatin1.md\nnotes/a.md\nnotes/b.md")


async def test_lists_a_folder(root: Path) -> None:
    assert (await listed(root, args(folder="notes"))).text == "notes/a.md\nnotes/b.md"


async def test_cuts_the_list_at_the_limit(root: Path) -> None:
    assert (await listed(root, args(limit=1))).text == "guide.md\n... and 3 more"


async def test_says_when_a_folder_has_no_documents(root: Path) -> None:
    assert (await listed(root, args(folder="empty"))).text == "(no Markdown files)"


@pytest.mark.parametrize("folder", ["missing", "guide.md"])
async def test_a_folder_that_does_not_exist_is_not_found(root: Path, folder: str) -> None:
    assert (await list_error(root, args(folder=folder))).code == "not_found"


async def test_listing_through_a_junction_outside_is_denied(root: Path) -> None:
    if sys.platform != "win32":  # a check in the body, so pyright on Linux skips the rest
        pytest.skip("junctions exist only on Windows")
    import _winapi  # Windows only; creating a junction needs no privileges

    _winapi.CreateJunction(str(root.parent / "outside"), str(root / "junction"))

    error = await list_error(root, args(folder="junction"))

    assert (error.code, error.detail) == ("access_denied", "outside_root")


# read_document


async def test_reads_all_blocks_of_a_file(root: Path) -> None:
    assert await read(root, args(path="guide.md")) == ToolOutput(passages=ALL_BLOCKS)


async def test_reads_the_blocks_under_a_heading_ignoring_case(root: Path) -> None:
    output = await read(root, args(path="guide.md", heading="WARRANTY"))

    assert output == ToolOutput(passages=ALL_BLOCKS[2:4])


async def test_cuts_the_blocks_at_max_blocks(root: Path) -> None:
    output = await read(root, args(path="guide.md", max_blocks=2))

    assert output == ToolOutput(text="4 more blocks not shown", passages=ALL_BLOCKS[:2])


async def test_a_heading_that_matches_nothing_is_not_an_error(root: Path) -> None:
    output = await read(root, args(path="guide.md", heading="price"))

    assert output == ToolOutput(text="(no blocks under that heading)")


async def test_reads_a_file_in_a_folder(root: Path) -> None:
    output = await read(root, args(path="notes/a.md"))

    assert output.passages == (Passage(SourceRef("notes/a.md", (), 1, 1), "a"),)


async def test_a_missing_file_is_not_found(root: Path) -> None:
    assert (await read_error(root, args(path="missing.md"))).code == "not_found"


async def test_a_secret_file_is_denied(root: Path) -> None:
    error = await read_error(root, args(path="id_rsa.md"))

    assert (error.code, error.detail) == ("access_denied", "sensitive_file")


async def test_a_file_that_is_not_utf8_fails_to_parse(root: Path) -> None:
    error = await read_error(root, args(path="latin1.md"))

    assert error.code == "parse_failed"
    assert "caf" not in error.detail


async def test_reading_through_a_junction_outside_is_denied(root: Path) -> None:
    if sys.platform != "win32":  # a check in the body, so pyright on Linux skips the rest
        pytest.skip("junctions exist only on Windows")
    import _winapi  # Windows only; creating a junction needs no privileges

    _winapi.CreateJunction(str(root.parent / "outside"), str(root / "junction"))

    error = await read_error(root, args(path="junction/x.md"))

    assert (error.code, error.detail) == ("access_denied", "outside_root")


# Invalid arguments are refused before the tool runs (rule 1)


@pytest.mark.parametrize(
    "arguments",
    [
        "{",
        "[]",
        '"guide.md"',
        args(folder="", extra=1),
        args(limit=0),
        args(limit=201),
        args(folder=".."),
        args(folder="notes/../.."),
        args(folder="/etc"),
        args(folder="C:/Windows"),
        args(folder="x" * 256),
    ],
)
async def test_list_documents_refuses_invalid_arguments(root: Path, arguments: str) -> None:
    assert (await list_error(root, arguments)).code == "invalid_arguments"


@pytest.mark.parametrize(
    "arguments",
    [
        args(),
        args(path=7),
        args(path="guide.txt"),
        args(path="../outside/x.md"),
        args(path="notes\\..\\..\\outside\\x.md"),
        args(path="/etc/x.md"),
        args(path="C:/x.md"),
        args(path="C:x.md"),
        args(path="\\\\server\\share\\x.md"),
        args(path="guide.md", heading="x" * 201),
        args(path="guide.md", max_blocks=0),
        args(path="guide.md", max_blocks=51),
        args(path="guide.md", unknown=True),
    ],
)
async def test_read_document_refuses_invalid_arguments(root: Path, arguments: str) -> None:
    assert (await read_error(root, arguments)).code == "invalid_arguments"


async def test_the_argument_error_does_not_repeat_the_value(root: Path) -> None:
    error = await read_error(root, args(path="../outside/secret-XYZZY.md"))

    assert "path" in error.detail
    assert "XYZZY" not in error.detail
