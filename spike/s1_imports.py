"""S1: import every key dependency and make one trivial call (docs/spike-plan.md)."""

import platform
import sys
import tempfile
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path

TMP = Path(__file__).resolve().parent.parent / "tmp"


def check_fastapi() -> str:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()

    @app.get("/ping")
    def ping() -> dict[str, str]:
        return {"ok": "yes"}

    return str(TestClient(app).get("/ping").json())


def check_uvicorn() -> str:
    import uvicorn

    return uvicorn.Config(app="x:y").host


def check_sse_starlette() -> str:
    from sse_starlette.sse import EventSourceResponse

    return EventSourceResponse.__name__


def check_pydantic() -> str:
    from pydantic import BaseModel

    class Event(BaseModel):
        seq: int
        kind: str

    return Event(seq=1, kind="answer_delta").model_dump_json()


def check_cryptography() -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    signature = key.sign(b"challenge")
    key.public_key().verify(signature, b"challenge")
    return "ed25519 sign/verify ok"


def check_mcp() -> str:
    from mcp.server.mcpserver import MCPServer

    return MCPServer("spike").name


def check_lancedb() -> str:
    import lancedb

    TMP.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TMP) as d:
        db = lancedb.connect(d)
        table = db.create_table("t", data=[{"vector": [0.1, 0.2], "text": "a"}])
        return f"rows={table.count_rows()}"


def check_pyarrow() -> str:
    import pyarrow as pa

    return str(pa.table({"a": [1, 2]}).num_rows)


def check_pystemmer() -> str:
    import Stemmer

    ru = Stemmer.Stemmer("russian").stemWord("документами")
    en = Stemmer.Stemmer("english").stemWord("documents")
    return f"{ru} / {en}"


def check_pypdfium2() -> str:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument.new()
    pdf.new_page(595, 842)
    return f"pages={len(pdf)}"


def check_markdown_it() -> str:
    from markdown_it import MarkdownIt
    from mdit_py_plugins.front_matter import front_matter_plugin

    tokens = MarkdownIt().use(front_matter_plugin).parse("---\na: 1\n---\n# Title\n")
    return ", ".join(t.type for t in tokens)


def check_docling() -> str:
    from docling.document_converter import DocumentConverter

    return DocumentConverter.__name__


def check_torch() -> str:
    import torch

    return f"cuda={torch.cuda.is_available()}, {torch.ones(2).sum().item()}"


def check_psutil() -> str:
    import psutil

    return f"rss={psutil.Process().memory_info().rss // 2**20} MiB"


CHECKS: dict[str, Callable[[], str]] = {
    "fastapi": check_fastapi,
    "uvicorn": check_uvicorn,
    "sse-starlette": check_sse_starlette,
    "pydantic": check_pydantic,
    "cryptography": check_cryptography,
    "mcp": check_mcp,
    "lancedb": check_lancedb,
    "pyarrow": check_pyarrow,
    "PyStemmer": check_pystemmer,
    "pypdfium2": check_pypdfium2,
    "markdown-it-py": check_markdown_it,
    "docling": check_docling,
    "torch": check_torch,
    "psutil": check_psutil,
}


def main() -> int:
    print(f"Python {sys.version.split()[0]} on {platform.platform()}")
    failed = 0
    for name, check in CHECKS.items():
        try:
            result = check()
            print(f"OK    {name} {version(name)}: {result}")
        except Exception as e:  # report every failure, keep going
            failed += 1
            print(f"FAIL  {name}: {type(e).__name__}: {e}")
    print(f"{len(CHECKS) - failed}/{len(CHECKS)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
