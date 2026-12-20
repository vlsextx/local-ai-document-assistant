"""Command line entry point: `docassist`."""

import argparse
from pathlib import Path
from typing import TextIO

import uvicorn
from pydantic import ValidationError

from docassist.api import create_app
from docassist.app.tools import ToolRegistry
from docassist.config import Settings
from docassist.domain.chat import ChatModelPort
from docassist.domain.judge import JudgeCase

HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="docassist", description="Run the core service.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port on 127.0.0.1")
    args = parser.parse_args(argv)
    try:
        Settings()  # fail at start on bad settings; the llama-server client will use them
    except ValidationError as error:
        parser.error(f"invalid settings: {error}")
    port: int = args.port
    uvicorn.run(create_app(), host=HOST, port=port)


async def ask(
    model: ChatModelPort, registry: ToolRegistry, question: str, *, out: TextIO, err: TextIO
) -> int:
    raise NotImplementedError


def load_case(path: Path) -> JudgeCase:
    raise NotImplementedError


async def judge(model: ChatModelPort, case: JudgeCase, *, out: TextIO, err: TextIO) -> int:
    raise NotImplementedError
