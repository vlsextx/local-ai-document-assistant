"""S5: Docling vs pypdfium2 on sample PDFs (docs/spike-plan.md).

Usage: uv run python s5_parse.py [--pages N] [--only NAME,...]
Each document is parsed in its own worker process (as the core would do), first with
pypdfium2, then with Docling (OCR off, local models, network blocked).
Writes Markdown output side by side to tmp/s5/ and prints numbers only.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "tmp"
DOCS = ROOT / "spike-docs"
OUT = ROOT / "s5"
MODELS = ROOT / "models" / "docling"


def block_network() -> list[str]:
    """Make every outgoing connection fail and record it."""
    import socket

    attempts: list[str] = []
    original = socket.socket.connect

    def connect(self: socket.socket, address: object) -> None:
        attempts.append(str(address))
        raise OSError("network blocked by the spike")

    socket.socket.connect = connect  # type: ignore[method-assign]
    _ = original
    return attempts


def worker(parser: str, path: Path, pages: int) -> dict[str, object]:
    import psutil

    attempts = block_network()
    init_seconds = 0.0
    start = time.perf_counter()
    if parser == "pypdfium2":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(path)
        n = min(pages, len(pdf))
        parts = [f"<!-- page {i + 1} -->\n{pdf[i].get_textpage().get_text_bounded()}" for i in range(n)]
        md, tables = "\n\n".join(parts), 0
    else:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts = PdfPipelineOptions(artifacts_path=str(MODELS), do_ocr=False, do_table_structure=True)
        converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        converter.initialize_pipeline(InputFormat.PDF)  # loads the models
        init_seconds = time.perf_counter() - start
        start = time.perf_counter()
        res = converter.convert(path, page_range=(1, pages))
        md, tables = res.document.export_to_markdown(), len(res.document.tables)
        n = len(res.document.pages)
    seconds = time.perf_counter() - start
    out = OUT / f"{path.stem}.{parser}.md"
    out.write_text(md, encoding="utf-8")
    mem = psutil.Process().memory_info()
    peak = getattr(mem, "peak_wset", mem.rss)  # peak working set on Windows
    return {"parser": parser, "file": path.name, "pages": n, "init_s": round(init_seconds, 1),
            "seconds": round(seconds, 1),
            "s_per_page": round(seconds / max(1, n), 2), "tables": tables, "chars": len(md),
            "peak_mb": peak // 2**20, "network_attempts": len(attempts)}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--pages", type=int, default=20)
    p.add_argument("--only", default="")
    p.add_argument("--worker", nargs=2, metavar=("PARSER", "PATH"))
    a = p.parse_args()
    if a.worker:
        print(json.dumps(worker(a.worker[0], Path(a.worker[1]), a.pages)))
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"}
    files = [f for f in sorted(DOCS.glob("*.pdf")) if not f.name.startswith("scan-")]
    if a.only:
        files = [f for f in files if f.stem in a.only.split(",")]
    rows = []
    for f in files:
        for parser in ("pypdfium2", "docling"):
            r = subprocess.run([sys.executable, __file__, "--pages", str(a.pages), "--worker", parser, str(f)],
                               capture_output=True, text=True, env=env, timeout=3600)
            lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
            row = json.loads(lines[-1]) if lines else {"parser": parser, "file": f.name,
                                                       "error": (r.stderr.strip().splitlines() or ["?"])[-1][:200]}
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    (OUT / "summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
