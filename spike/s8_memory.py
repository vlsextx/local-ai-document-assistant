"""S8: memory and indexing throughput while the LLM answers (docs/spike-plan.md).

Usage: uv run python s8_memory.py [--workers 1,2,4] [--pages N]
For each worker count: long-lived Docling workers parse the first N pages of each sample PDF,
while one thread runs agent tasks against the LLM and another embeds chunks (as an indexing run would).
A sampler records system memory and the memory of our processes.
"""

import argparse
import json
import multiprocessing as mp
import os
import statistics
import sys
import threading
import time
from pathlib import Path

import httpx
import psutil

ROOT = Path(__file__).resolve().parent.parent / "tmp"
DOCS = ROOT / "spike-docs"
MODELS = ROOT / "models" / "docling"
URL = "http://127.0.0.1:9931"

_converter = None


def init_worker(threads: int) -> None:
    global _converter
    os.environ["HF_HUB_OFFLINE"] = "1"
    import torch
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    torch.set_num_threads(threads)
    opts = PdfPipelineOptions(artifacts_path=str(MODELS), do_ocr=False, do_table_structure=True)
    opts.accelerator_options.num_threads = threads
    _converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    _converter.initialize_pipeline(InputFormat.PDF)


def parse(job: tuple[str, int]) -> int:
    path, pages = job
    assert _converter is not None
    res = _converter.convert(path, page_range=(1, pages))
    return len(res.document.pages)


class Sampler(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.peak_system = 0
        self.peak_ours = 0
        self.peak_llama = 0
        self.peak_workers = 0

    def run(self) -> None:
        me = psutil.Process()
        while not self.stop.is_set():
            self.peak_system = max(self.peak_system, psutil.virtual_memory().used)
            llama = workers = 0
            for p in psutil.process_iter(["name", "memory_info"]):
                name = (p.info["name"] or "").lower()
                if name.startswith("llama-server"):
                    llama += p.info["memory_info"].rss
            for child in me.children(recursive=True):
                try:
                    workers += child.memory_info().rss
                except psutil.Error:
                    pass
            self.peak_llama = max(self.peak_llama, llama)
            self.peak_workers = max(self.peak_workers, workers)
            self.peak_ours = max(self.peak_ours, llama + workers + me.memory_info().rss)
            time.sleep(0.5)


def llm_load(stop: threading.Event, stats: dict[str, list[float]]) -> None:
    from s2_agent import run_task
    from s2_corpus import TASKS

    with httpx.Client(timeout=600) as c:
        i = 0
        while not stop.is_set():
            res, _ = run_task(c, URL, "Qwen3.5-9B-DeepSeek-V4-Flash-MTP", TASKS[i % len(TASKS)], v2=True)
            stats["task_s"].append(res.wall_s)
            stats["tok_s"] += res.gen_tokens_per_s
            stats["ok"].append(float(res.expect_ok and res.answer_lang_ok))
            i += 1


def embed_load(stop: threading.Event, stats: dict[str, list[float]]) -> None:
    from s3_embeddings import chunk_texts

    texts = chunk_texts(32, 1600, 5)
    with httpx.Client(timeout=600) as c:
        while not stop.is_set():
            t = time.perf_counter()
            c.post(f"{URL}/v1/embeddings", json={"model": "bge-m3", "input": texts}).raise_for_status()
            stats["emb_chunks_s"].append(32 / (time.perf_counter() - t))


def run(workers: int, pages: int, cores: int) -> dict[str, object]:
    files = [str(f) for f in sorted(DOCS.glob("*.pdf")) if not f.name.startswith(("scan-", "mixed-"))]
    stats: dict[str, list[float]] = {"task_s": [], "tok_s": [], "ok": [], "emb_chunks_s": []}
    sampler = Sampler()
    sampler.start()
    stop = threading.Event()
    loads = [threading.Thread(target=llm_load, args=(stop, stats), daemon=True),
             threading.Thread(target=embed_load, args=(stop, stats), daemon=True)]
    for t in loads:
        t.start()
    t0 = time.perf_counter()
    with mp.get_context("spawn").Pool(workers, initializer=init_worker, initargs=(max(1, cores // workers),)) as pool:
        t_init = time.perf_counter() - t0
        t1 = time.perf_counter()
        total_pages = sum(pool.imap_unordered(parse, [(f, pages) for f in files]))
        t_parse = time.perf_counter() - t1
    stop.set()
    for t in loads:
        t.join(timeout=900)
    sampler.stop.set()
    sampler.join()
    med = lambda xs: round(statistics.median(xs), 1) if xs else None  # noqa: E731
    return {
        "workers": workers, "threads_per_worker": max(1, cores // workers), "pages": total_pages,
        "parse_s": round(t_parse, 1), "pages_per_min": round(total_pages / t_parse * 60, 1),
        "pool_start_s": round(t_init, 1),
        "peak_system_gb": round(sampler.peak_system / 2**30, 1),
        "peak_ours_gb": round(sampler.peak_ours / 2**30, 1),
        "peak_llama_gb": round(sampler.peak_llama / 2**30, 1),
        "peak_workers_gb": round(sampler.peak_workers / 2**30, 1),
        "llm_tasks": len(stats["task_s"]), "llm_task_s_median": med(stats["task_s"]),
        "llm_tok_s_median": med(stats["tok_s"]), "llm_ok": f"{int(sum(stats['ok']))}/{len(stats['ok'])}",
        "embed_chunks_s_median": med(stats["emb_chunks_s"]),
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--workers", default="1,2,4")
    p.add_argument("--pages", type=int, default=10)
    a = p.parse_args()
    cores = psutil.cpu_count(logical=False) or 4
    base = psutil.virtual_memory().used
    print(json.dumps({"cores": cores, "ram_total_gb": round(psutil.virtual_memory().total / 2**30, 1),
                      "used_before_gb": round(base / 2**30, 1)}), flush=True)
    for n in (int(x) for x in a.workers.split(",")):
        print(json.dumps(run(n, a.pages, cores)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
