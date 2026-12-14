"""Smoke test: the `docassist` command starts a real server that answers over the network."""

import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx2
import pytest

STARTUP_TIMEOUT_S = 20.0


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def core_url() -> Iterator[str]:
    port = free_port()
    process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell, no outside input
        [sys.executable, "-m", "docassist", "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_core_starts_and_answers_health(core_url: str) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        try:
            response = httpx2.get(f"{core_url}/health")
            break
        except httpx2.TransportError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
