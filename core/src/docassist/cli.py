"""Command line entry point: `docassist`."""

import argparse

import uvicorn

from docassist.api import create_app

HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="docassist", description="Run the core service.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port on 127.0.0.1")
    args = parser.parse_args(argv)
    port: int = args.port
    uvicorn.run(create_app(), host=HOST, port=port)
