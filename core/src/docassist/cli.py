"""Command line entry point: `docassist`."""

import uvicorn

from docassist.api import create_app

HOST = "127.0.0.1"
PORT = 8765


def main() -> None:
    uvicorn.run(create_app(), host=HOST, port=PORT)
