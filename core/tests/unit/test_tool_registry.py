"""Tool registry (docs/specs/agent-loop.md, rules 3-4)."""

import json

import pytest

from docassist.app.tools import ToolRegistry
from docassist.domain.agent import CitedSource, Passage, SourceRef, ToolError, ToolOutput
from docassist.domain.chat import ToolCall, ToolSpec


class FakeTool:
    """Returns a fixed output, or raises a fixed error, and records its arguments."""

    def __init__(self, name: str, result: ToolOutput | Exception) -> None:
        self._name = name
        self._result = result
        self.arguments: list[str] = []

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(self._name, f"the {self._name} tool", {"type": "object"})

    async def run(self, arguments: str) -> ToolOutput:
        self.arguments.append(arguments)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def source(path: str, line: int, *heading: str) -> SourceRef:
    return SourceRef(path, heading, line, line + 1)


PASSAGES = (
    Passage(source("guide.md", 5, "Pump", "Warranty"), "24 months."),
    Passage(source("notes/a.md", 1), "a"),
)


def call(name: str, arguments: str = "{}") -> ToolCall:
    return ToolCall(f"call-{name}", name, arguments)


# Allowlist


def test_lists_the_specs_of_its_tools() -> None:
    registry = ToolRegistry([FakeTool("one", ToolOutput("x")), FakeTool("two", ToolOutput("y"))])

    assert [spec.name for spec in registry.specs] == ["one", "two"]


async def test_runs_a_known_tool_with_the_model_arguments() -> None:
    tool = FakeTool("list_documents", ToolOutput("a.md\nb.md"))

    result = await ToolRegistry([tool]).run(call("list_documents", '{"folder": ""}'))

    assert result == ("a.md\nb.md", None, ())
    assert tool.arguments == ['{"folder": ""}']


async def test_an_unknown_tool_gives_a_structured_error_with_the_allowlist() -> None:
    registry = ToolRegistry([FakeTool("list_documents", ToolOutput("x"))])

    content, error, sources = await registry.run(call("delete_everything"))

    assert json.loads(content) == {
        "error": "unknown_tool",
        "detail": "delete_everything",
        "allowed": ["list_documents"],
    }
    assert (error, sources) == ("unknown_tool", ())


async def test_cuts_a_long_unknown_tool_name() -> None:
    content, _, _ = await ToolRegistry([]).run(call("x" * 500))

    assert json.loads(content)["detail"] == "x" * 64


async def test_a_tool_error_gives_its_code_and_detail() -> None:
    tool = FakeTool("read_document", ToolError("access_denied", "outside_root"))

    content, error, sources = await ToolRegistry([tool]).run(call("read_document"))

    assert json.loads(content) == {"error": "access_denied", "detail": "outside_root"}
    assert (error, sources) == ("access_denied", ())


async def test_an_unexpected_exception_propagates() -> None:
    tool = FakeTool("read_document", RuntimeError("bug"))

    with pytest.raises(RuntimeError):
        await ToolRegistry([tool]).run(call("read_document"))


# Rendering and citation ids


async def test_renders_passages_with_citation_ids() -> None:
    registry = ToolRegistry([FakeTool("read_document", ToolOutput(passages=PASSAGES))])

    content, error, sources = await registry.run(call("read_document"))

    assert content == (
        "[S1] guide.md > Pump > Warranty (lines 5-6)\n24 months.\n\n[S2] notes/a.md (lines 1-2)\na"
    )
    assert error is None
    assert sources == (CitedSource("S1", PASSAGES[0].source), CitedSource("S2", PASSAGES[1].source))


async def test_citation_ids_go_on_across_calls_of_one_turn() -> None:
    registry = ToolRegistry([FakeTool("read_document", ToolOutput(passages=PASSAGES))])

    await registry.run(call("read_document"))
    content, _, sources = await registry.run(call("read_document"))

    assert content.startswith("[S3] guide.md")
    assert [s.id for s in sources] == ["S3", "S4"]


async def test_puts_the_tool_text_after_the_passages() -> None:
    output = ToolOutput(text="4 more blocks not shown", passages=PASSAGES[1:])
    registry = ToolRegistry([FakeTool("read_document", output)])

    content, _, _ = await registry.run(call("read_document"))

    assert content == "[S1] notes/a.md (lines 1-2)\na\n\n4 more blocks not shown"


async def test_says_when_a_tool_returned_nothing() -> None:
    content, error, _ = await ToolRegistry([FakeTool("t", ToolOutput())]).run(call("t"))

    assert (content, error) == ("(no result)", None)


# Output limit


async def test_drops_whole_passages_that_do_not_fit() -> None:
    first = "[S1] guide.md > Pump > Warranty (lines 5-6)\n24 months."
    registry = ToolRegistry(
        [FakeTool("read_document", ToolOutput(passages=PASSAGES))], max_output_chars=len(first)
    )

    content, _, sources = await registry.run(call("read_document"))

    assert content == first + "\n\n[1 more fragments not shown]"
    assert [s.id for s in sources] == ["S1"]  # a dropped passage gets no id


async def test_the_separator_counts_against_the_limit() -> None:
    first = "[S1] guide.md > Pump > Warranty (lines 5-6)\n24 months."
    second = "[S2] notes/a.md (lines 1-2)\na"
    limit = len(first) + 2 + len(second) - 1  # two characters of separator between them
    registry = ToolRegistry(
        [FakeTool("read_document", ToolOutput(passages=PASSAGES))], max_output_chars=limit
    )

    _, _, sources = await registry.run(call("read_document"))

    assert [s.id for s in sources] == ["S1"]


async def test_ids_of_dropped_passages_are_not_used() -> None:
    registry = ToolRegistry(
        [FakeTool("read_document", ToolOutput(passages=PASSAGES))], max_output_chars=60
    )

    await registry.run(call("read_document"))
    _, _, sources = await registry.run(call("read_document"))

    assert [s.id for s in sources] == ["S2"]


async def test_cuts_long_text() -> None:
    registry = ToolRegistry([FakeTool("list_documents", ToolOutput("x" * 25))], max_output_chars=10)

    content, _, _ = await registry.run(call("list_documents"))

    assert content == "x" * 10 + "\n[truncated: 15 more characters]"


async def test_text_that_fits_is_not_cut() -> None:
    registry = ToolRegistry([FakeTool("list_documents", ToolOutput("x" * 10))], max_output_chars=10)

    assert (await registry.run(call("list_documents")))[0] == "x" * 10
