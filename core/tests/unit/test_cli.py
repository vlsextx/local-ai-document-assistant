"""Commands `docassist ask` and `docassist judge` (docs/specs/agent-loop.md, docs/specs/answer-judge.md)."""

import io
import json
from pathlib import Path

import pytest
from fakes import FakeChatModel, FakeTool

from docassist import cli
from docassist.app.tools import ToolRegistry
from docassist.domain.agent import Passage, SourceRef, ToolOutput
from docassist.domain.chat import (
    ChatEvent,
    ContentDelta,
    Finished,
    FinishReason,
    ModelError,
    ModelErrorReason,
    ReasoningDelta,
    ToolCall,
    ToolCallRequested,
)
from docassist.domain.judge import JudgeCase, JudgedFragment

SOURCE = SourceRef("guide.md", ("Pump", "Warranty"), 7, 7)
READ_CALL = ToolCall("c1", "read_document", '{"path": "guide.md"}')


def read_tool() -> FakeTool:
    return FakeTool("read_document", ToolOutput(passages=(Passage(SOURCE, "24 months."),)))


def tool_step() -> tuple[ChatEvent, ...]:
    return (ReasoningDelta("look"), ToolCallRequested(READ_CALL), Finished(FinishReason.TOOL_CALLS))


async def ask(model: FakeChatModel) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = await cli.ask(model, ToolRegistry([read_tool()]), "Warranty?", out=out, err=err)
    return code, out.getvalue(), err.getvalue()


# ask


async def test_ask_prints_the_answer_and_its_sources() -> None:
    model = FakeChatModel(
        tool_step(), (ContentDelta("24 months [S1]."), Finished(FinishReason.STOP))
    )

    code, out, err = await ask(model)

    assert code == 0
    assert out == "24 months [S1].\n\nSources:\n[S1] guide.md > Pump > Warranty (lines 7-7)\n"
    assert "look" in err
    assert '-> read_document({"path": "guide.md"})' in err
    assert "<- [S1] guide.md > Pump > Warranty (lines 7-7)" in err
    assert "finish: answered" in err


async def test_ask_prints_a_tool_error_code() -> None:
    model = FakeChatModel(
        (ToolCallRequested(ToolCall("c1", "nope", "{}")), Finished(FinishReason.TOOL_CALLS)),
        (ContentDelta("no"), Finished(FinishReason.STOP)),
    )

    _, _, err = await ask(model)

    assert "<- error: unknown_tool" in err


async def test_ask_does_not_dim_reasoning_when_stderr_is_not_a_terminal() -> None:
    model = FakeChatModel((ReasoningDelta("look"), ContentDelta("x"), Finished(FinishReason.STOP)))

    _, _, err = await ask(model)

    assert "\x1b[" not in err


async def test_ask_fails_when_the_turn_is_not_answered() -> None:
    model = FakeChatModel(
        tool_step(),
        tool_step(),
        tool_step(),
        tool_step(),
        tool_step(),
        tool_step(),
        tool_step(),
        tool_step(),
    )

    code, _, err = await ask(model)

    assert code == 1
    assert "finish: step_limit" in err


async def test_ask_reports_a_model_error() -> None:
    model = FakeChatModel((ModelError(ModelErrorReason.UNAVAILABLE),))

    code, _, err = await ask(model)

    assert code == 2
    assert "model error: unavailable" in err


def test_ask_stops_on_a_root_that_is_not_a_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # no `.env` of the machine

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["ask", "--root", str(tmp_path / "missing"), "Warranty?"])

    assert excinfo.value.code == 2
    assert "not a folder" in capsys.readouterr().err


# judge


CASE = {
    "question": "Warranty?",
    "fragments": [{"id": "S1", "text": "24 months."}],
    "answer": "24 months [S1].",
}
VALID_OUTPUT = json.dumps(
    {
        "verdict": "supported",
        "cited_fragments": ["S1"],
        "unsupported_claims": [],
        "general_knowledge_marked": False,
        "reasoning": "Backed by S1.",
    }
)


def write_case(tmp_path: Path, case: object) -> Path:
    path = tmp_path / "case.json"
    path.write_text(json.dumps(case), encoding="utf-8")
    return path


def test_loads_a_judge_case(tmp_path: Path) -> None:
    case = cli.load_case(write_case(tmp_path, CASE))

    assert case == JudgeCase("Warranty?", (JudgedFragment("S1", "24 months."),), "24 months [S1].")


@pytest.mark.parametrize(
    "broken",
    [
        {"question": "Warranty?", "fragments": []},
        CASE | {"fragments": [{"id": "S1", "text": "a"}, {"id": "S1", "text": "b"}]},
        CASE | {"extra": 1},
        ["not", "an", "object"],
    ],
)
def test_refuses_an_invalid_judge_case(tmp_path: Path, broken: object) -> None:
    with pytest.raises(ValueError, match="invalid case"):
        cli.load_case(write_case(tmp_path, broken))


async def test_judge_prints_the_judgement_as_json(tmp_path: Path) -> None:
    model = FakeChatModel((ContentDelta(VALID_OUTPUT), Finished(FinishReason.STOP)))
    out, err = io.StringIO(), io.StringIO()

    code = await cli.judge(model, cli.load_case(write_case(tmp_path, CASE)), out=out, err=err)

    assert code == 0
    assert json.loads(out.getvalue()) == json.loads(VALID_OUTPUT)


async def test_judge_reports_a_judge_error(tmp_path: Path) -> None:
    not_json = (ContentDelta("no"), Finished(FinishReason.STOP))
    model = FakeChatModel(not_json, not_json, not_json)
    out, err = io.StringIO(), io.StringIO()

    code = await cli.judge(model, cli.load_case(write_case(tmp_path, CASE)), out=out, err=err)

    assert code == 1
    assert out.getvalue() == ""
    assert "judge failed: invalid_output after 3 attempt(s)" in err.getvalue()


def test_judge_stops_on_an_invalid_case_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["judge", str(write_case(tmp_path, {"question": 1}))])

    assert excinfo.value.code == 2
    assert "invalid case" in capsys.readouterr().err
