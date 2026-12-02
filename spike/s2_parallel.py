"""S2: two users at once. Runs pairs of tasks one after another, then at the same time.

Usage: uv run python s2_parallel.py [--url URL] [--model NAME] [--label NAME]
With one server slot the second request waits; with two slots each gets half the context.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from s2_agent import OUT, run_task
from s2_corpus import TASKS

PAIRS = [("en-07", "ru-01"), ("en-03", "ru-05"), ("en-05", "ru-07")]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:9931")
    p.add_argument("--model", default="Qwen3.5-9B-DeepSeek-V4-Flash-MTP")
    p.add_argument("--label", default="parallel")
    a = p.parse_args()
    by_id = {t.id: t for t in TASKS}
    rows = []
    with httpx.Client(timeout=900) as client:
        for x, y in PAIRS:
            seq = []
            for tid in (x, y):
                res, _ = run_task(client, a.url, a.model, by_id[tid], v2=True)
                seq.append(res.wall_s)
            start = time.perf_counter()
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(run_task, client, a.url, a.model, by_id[tid], True) for tid in (x, y)]
                par = [f.result()[0] for f in futures]
            both = round(time.perf_counter() - start, 1)
            row = {"pair": f"{x}+{y}", "sequential_s": seq, "sequential_total_s": round(sum(seq), 1),
                   "parallel_each_s": [r.wall_s for r in par], "parallel_total_s": both,
                   "parallel_ok": [r.expect_ok and r.answer_lang_ok for r in par]}
            rows.append(row)
            print(json.dumps(row), flush=True)
    out = OUT / a.label
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
