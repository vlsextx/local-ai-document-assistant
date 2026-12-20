"""Read-only agent tools on one document location (docs/specs/agent-loop.md, Tools)."""

from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from docassist.adapters.files import AccessDeniedError, FileSandbox
from docassist.adapters.parsing import parse_markdown
from docassist.domain.agent import Passage, SourceRef, ToolError, ToolOutput
from docassist.domain.chat import ToolSpec
from docassist.domain.document import ParseError

MARKDOWN = (".md",)
MAX_DETAIL_CHARS = 300


def _relative(value: str) -> str:
    """Refuse absolute paths, drives and `..` before the sandbox sees them (rule 1)."""
    windows = PureWindowsPath(value)
    parts = value.replace("\\", "/").split("/")
    if windows.drive or windows.root or ".." in parts:
        raise ValueError("must be a path relative to the location, without '..'")
    return value


def _markdown(value: str) -> str:
    if not value.lower().endswith(".md"):
        raise ValueError("must be a Markdown file ending with .md")
    return value


type RelativePath = Annotated[str, Field(max_length=255), AfterValidator(_relative)]


class _ListArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: RelativePath = Field(default="", description="Folder in the location; empty for all")
    limit: Annotated[int, Field(ge=1, le=200)] = 50


class _ReadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: Annotated[RelativePath, AfterValidator(_markdown)] = Field(
        description="Path of the document, as list_documents gives it"
    )
    heading: Annotated[str | None, Field(max_length=200)] = Field(
        default=None, description="Read only the blocks under a heading whose title contains this"
    )
    max_blocks: Annotated[int, Field(ge=1, le=50)] = 20


def _parse[T: BaseModel](model: type[T], arguments: str) -> T:
    try:
        return model.model_validate_json(arguments)
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'arguments'}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)
        ]
        raise ToolError("invalid_arguments", "; ".join(problems)[:MAX_DETAIL_CHARS]) from None


class ListDocumentsTool:
    def __init__(self, sandbox: FileSandbox) -> None:
        self._sandbox = sandbox

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="list_documents",
            description=(
                "List the Markdown documents in the document location or in one of its folders. "
                "Returns their paths, one per line."
            ),
            parameters=_ListArgs.model_json_schema(),
        )

    async def run(self, arguments: str) -> ToolOutput:
        args = _parse(_ListArgs, arguments)
        try:
            files = self._sandbox.list_files(args.folder, suffixes=MARKDOWN)
        except AccessDeniedError as error:
            raise ToolError("access_denied", error.reason.value) from None
        except FileNotFoundError, NotADirectoryError:
            raise ToolError("not_found", "no such folder") from None
        if not files:
            return ToolOutput(text="(no Markdown files)")
        text = "\n".join(files[: args.limit])
        if (more := len(files) - args.limit) > 0:
            text += f"\n... and {more} more"
        return ToolOutput(text=text)


class ReadDocumentTool:
    def __init__(self, sandbox: FileSandbox) -> None:
        self._sandbox = sandbox

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="read_document",
            description=(
                "Read a Markdown document as fragments, each with a citation token to copy into "
                "the answer. Optionally only the part under one heading."
            ),
            parameters=_ReadArgs.model_json_schema(),
        )

    async def run(self, arguments: str) -> ToolOutput:
        args = _parse(_ReadArgs, arguments)
        try:
            document = parse_markdown(self._sandbox.read_bytes(args.path))
        except AccessDeniedError as error:
            raise ToolError("access_denied", error.reason.value) from None
        except FileNotFoundError:
            raise ToolError("not_found", "no such file") from None
        except ParseError as error:
            raise ToolError("parse_failed", str(error)) from None
        blocks = document.blocks
        if args.heading is not None:
            needle = args.heading.casefold()
            blocks = tuple(
                block for block in blocks if any(needle in h.casefold() for h in block.heading_path)
            )
            if not blocks:
                return ToolOutput(text="(no blocks under that heading)")
        path = PurePosixPath(args.path.replace("\\", "/")).as_posix()
        passages = tuple(
            Passage(SourceRef(path, b.heading_path, b.line_start, b.line_end), b.text)
            for b in blocks[: args.max_blocks]
        )
        more = len(blocks) - args.max_blocks
        return ToolOutput(
            text=f"{more} more blocks not shown" if more > 0 else "", passages=passages
        )
