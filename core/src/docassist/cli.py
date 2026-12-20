"""Command line entry point: `docassist` (service), `docassist ask`, `docassist judge`."""

import argparse
import asyncio
import io
import json
import logging
import sys
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Annotated, TextIO

import uvicorn
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from docassist.adapters.files import FileSandbox
from docassist.adapters.llm import LlamaChatModel, create_client
from docassist.adapters.tools import ListDocumentsTool, ReadDocumentTool
from docassist.api import create_app
from docassist.app.agent import run_agent
from docassist.app.judge import judge_answer
from docassist.app.tools import ToolRegistry
from docassist.config import Settings
from docassist.domain.agent import AgentFinished, AgentFinishReason, ToolFinished, ToolStarted
from docassist.domain.chat import ChatModelPort, ContentDelta, ModelError, ReasoningDelta, Refused
from docassist.domain.judge import JudgeCase, JudgedFragment, JudgeError

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DIM, RESET = chr(27) + "[2m", chr(27) + "[0m"  # ANSI codes for the reasoning on a terminal

type _Command = Callable[[ChatModelPort], Awaitable[int]]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="docassist", description="Run the core service.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port on 127.0.0.1")
    commands = parser.add_subparsers(dest="command")
    ask_parser = commands.add_parser("ask", help="answer a question from one document folder")
    ask_parser.add_argument("--root", required=True, help="the document folder")
    ask_parser.add_argument("question")
    judge_parser = commands.add_parser("judge", help="judge an answer for the eval set")
    judge_parser.add_argument("case", help="JSON file with question, fragments and answer")
    args = parser.parse_args(argv)
    try:
        settings = Settings()  # fail at start on bad settings
    except ValidationError as error:
        parser.error(f"invalid settings: {error}")

    match args.command:
        case "ask":
            try:
                sandbox = FileSandbox(Path(args.root))
            except FileNotFoundError, NotADirectoryError:
                parser.error(f"the root is not a folder: {args.root}")
            registry = ToolRegistry([ListDocumentsTool(sandbox), ReadDocumentTool(sandbox)])
            question: str = args.question
            sys.exit(
                _with_model(
                    settings, lambda m: ask(m, registry, question, out=sys.stdout, err=sys.stderr)
                )
            )
        case "judge":
            try:
                case = load_case(Path(args.case))
            except (OSError, ValueError) as error:
                parser.error(str(error))
            sys.exit(
                _with_model(settings, lambda m: judge(m, case, out=sys.stdout, err=sys.stderr))
            )
        case _:
            port: int = args.port
            uvicorn.run(create_app(), host=HOST, port=port)


def _with_model(settings: Settings, command: _Command) -> int:
    """Run a command against `llama-server`, with the request metrics logged to stderr."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # model text may not fit a legacy code page
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(message)s")
    logging.getLogger("docassist.llm").setLevel(logging.INFO)
    api_key = settings.llama_api_key.get_secret_value() if settings.llama_api_key else None

    async def run() -> int:
        url = str(settings.llama_url)
        async with create_client(
            url, api_key=api_key, read_timeout=settings.llama_timeout_seconds
        ) as client:
            return await command(LlamaChatModel(client, model=settings.llama_model))

    return asyncio.run(run())


async def ask(
    model: ChatModelPort, registry: ToolRegistry, question: str, *, out: TextIO, err: TextIO
) -> int:
    """Stream one agent turn: the answer to `out`, reasoning and tool calls to `err`."""
    dim = err.isatty()
    try:
        async for event in run_agent(model, registry, question):
            match event:
                case ReasoningDelta(text=text):
                    err.write(f"{DIM}{text}{RESET}" if dim else text)
                case ContentDelta(text=text) | Refused(text=text):
                    out.write(text)
                case ToolStarted(call=call):
                    err.write(f"\n-> {call.name}({call.arguments})\n")
                case ToolFinished(content=content, error=error):
                    summary = f"error: {error}" if error else content.split("\n", 1)[0]
                    err.write(f"<- {summary}\n")
                case AgentFinished(reason=reason, sources=sources):
                    out.write("\n")
                    if sources:
                        out.write("\nSources:\n")
                        for cited in sources:
                            where = " > ".join((cited.source.path, *cited.source.heading_path))
                            lines = f"{cited.source.line_start}-{cited.source.line_end}"
                            out.write(f"[{cited.id}] {where} (lines {lines})\n")
                    err.write(f"\nfinish: {reason.value}\n")
                    return 0 if reason is AgentFinishReason.ANSWERED else 1
            out.flush()
            err.flush()
    except ModelError as error:
        err.write(f"\nmodel error: {error}\n")
        return 2
    return 1  # the loop always ends with AgentFinished


class _CaseFragment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(min_length=1)]
    text: str


class _CaseFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    fragments: list[_CaseFragment]
    answer: str

    @field_validator("fragments")
    @classmethod
    def _unique_ids(cls, fragments: Sequence[_CaseFragment]) -> Sequence[_CaseFragment]:
        if len({f.id for f in fragments}) != len(fragments):
            raise ValueError("fragment ids must be unique")
        return fragments


def load_case(path: Path) -> JudgeCase:
    """Read a judge case file; a bad file raises `ValueError("invalid case: ...")`."""
    try:
        case = _CaseFile.model_validate_json(path.read_bytes())
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc']) or 'case'}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False)
        )
        raise ValueError(f"invalid case: {problems}") from None
    fragments = tuple(JudgedFragment(f.id, f.text) for f in case.fragments)
    return JudgeCase(case.question, fragments, case.answer)


async def judge(model: ChatModelPort, case: JudgeCase, *, out: TextIO, err: TextIO) -> int:
    """Print the judgement as JSON to `out`."""
    try:
        judgement = await judge_answer(model, case)
    except JudgeError as error:
        err.write(f"judge failed: {error}\n")
        return 1
    except ModelError as error:
        err.write(f"model error: {error}\n")
        return 2
    result = {
        "verdict": judgement.verdict.value,
        "cited_fragments": list(judgement.cited_fragments),
        "unsupported_claims": list(judgement.unsupported_claims),
        "general_knowledge_marked": judgement.general_knowledge_marked,
        "reasoning": judgement.reasoning,
    }
    out.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return 0
