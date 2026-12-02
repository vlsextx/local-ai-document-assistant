"""S3: embeddings and reranker on llama-server (docs/spike-plan.md).

Usage: uv run python s3_embeddings.py [--url URL]
Prints load time, embedding throughput, reranking time and cross-lingual retrieval.
"""

import argparse
import math
import random
import statistics
import sys
import time
from typing import Any

import httpx
import psutil

from s2_corpus import FRAGMENTS
from s2_agent import FILLER_SENTENCES
from s3_passages import EN_PASSAGES, EN_QUERIES, RU_PASSAGES, RU_QUERIES

EMB = "bge-m3"
RERANK = "bge-reranker-v2-m3"


def embed(c: httpx.Client, url: str, texts: list[str]) -> list[list[float]]:
    r = c.post(f"{url}/v1/embeddings", json={"model": EMB, "input": texts})
    r.raise_for_status()
    return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


def rerank(c: httpx.Client, url: str, query: str, docs: list[str]) -> list[float]:
    r = c.post(f"{url}/v1/rerank", json={"model": RERANK, "query": query, "documents": docs})
    r.raise_for_status()
    scores = [0.0] * len(docs)
    for item in r.json()["results"]:
        scores[item["index"]] = item["relevance_score"]
    return scores


def cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def chunk_texts(n: int, chars: int, seed: int) -> list[str]:
    """Pseudo-chunks of about `chars` characters, mixed English and Russian."""
    rnd = random.Random(seed)
    pool = FILLER_SENTENCES + EN_PASSAGES + RU_PASSAGES + [f.text for f in FRAGMENTS]
    out = []
    for _ in range(n):
        parts: list[str] = []
        while sum(len(p) + 1 for p in parts) < chars:
            parts.append(rnd.choice(pool))
        out.append(" ".join(parts)[:chars])
    return out


def tokens_of(c: httpx.Client, url: str, text: str) -> int:
    r = c.post(f"{url}/tokenize", json={"model": EMB, "content": text})
    return len(r.json()["tokens"]) if r.status_code == 200 else -1


def llama_rss_mb() -> dict[str, int]:
    """Resident memory of each llama-server process, by the model it serves."""
    out: dict[str, int] = {}
    for p in psutil.process_iter(["name", "cmdline", "memory_info"]):
        if (p.info["name"] or "").lower().startswith("llama-server") and p.info["cmdline"]:
            cmd = p.info["cmdline"]
            alias = cmd[cmd.index("--alias") + 1] if "--alias" in cmd else "router"
            out[alias] = p.info["memory_info"].rss // 2**20
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:9931")
    a = p.parse_args()
    url = a.url
    with httpx.Client(timeout=900) as c:
        # 1. Load on first request
        t = time.perf_counter()
        v = embed(c, url, ["hello"])[0]
        print(f"embedding model: first request (with load) {time.perf_counter() - t:.1f} s, "
              f"dim={len(v)}, norm={math.sqrt(sum(x * x for x in v)):.3f}")
        t = time.perf_counter()
        rerank(c, url, "hello", ["hello", "bye"])
        print(f"reranker: first request (with load) {time.perf_counter() - t:.1f} s")
        print("memory (RSS, MB):", llama_rss_mb())

        # 2. Throughput on ~400-token chunks
        sample = chunk_texts(1, 1600, 0)[0]
        print(f"chunk of 1600 chars = {tokens_of(c, url, sample)} tokens (bge-m3 tokenizer)")
        for batch in (1, 8, 32):
            texts = chunk_texts(64, 1600, batch)
            t = time.perf_counter()
            for i in range(0, len(texts), batch):
                embed(c, url, texts[i:i + batch])
            dt = time.perf_counter() - t
            print(f"embeddings, batch {batch:2}: {len(texts) / dt:5.1f} chunks/s")

        # 3. Reranking 50 candidates
        cands = chunk_texts(50, 1600, 99)
        times = []
        for q in ("How is the backup stored?", "Как поливать огурцы?", "What did the committee approve?"):
            t = time.perf_counter()
            rerank(c, url, q, cands)
            times.append(time.perf_counter() - t)
        print(f"rerank 50 x ~400-token candidates: {[round(x, 1) for x in times]} s")
        cands_short = chunk_texts(50, 600, 98)
        t = time.perf_counter()
        rerank(c, url, "How is the backup stored?", cands_short)
        print(f"rerank 50 x ~150-token candidates: {time.perf_counter() - t:.1f} s")
        print("memory (RSS, MB):", llama_rss_mb())

        # 4. Cross-lingual retrieval: pool = all passages + S2 fragments + filler
        pool = EN_PASSAGES + RU_PASSAGES + [f.text for f in FRAGMENTS] + FILLER_SENTENCES
        pool_vecs = embed(c, url, pool)
        for name, queries, offset in (("ru query -> en passage", RU_QUERIES, 0),
                                      ("en query -> ru passage", EN_QUERIES, len(EN_PASSAGES))):
            qvecs = embed(c, url, queries)
            ranks, rr_ranks = [], []
            for i, qv in enumerate(qvecs):
                order = sorted(range(len(pool)), key=lambda j: -cos(qv, pool_vecs[j]))
                ranks.append(order.index(offset + i) + 1)
                top = order[:10]
                scores = rerank(c, url, queries[i], [pool[j] for j in top])
                rr = [top[k] for k in sorted(range(len(top)), key=lambda k: -scores[k])]
                rr_ranks.append(rr.index(offset + i) + 1 if offset + i in rr else 99)
            print(f"{name}: vector top-1 {sum(r == 1 for r in ranks)}/10, top-5 {sum(r <= 5 for r in ranks)}/10, "
                  f"ranks {ranks}; after rerank top-1 {sum(r == 1 for r in rr_ranks)}/10, ranks {rr_ranks}")

        # 5. Similarity sanity: translation pairs vs unrelated
        en = "The meeting was moved to Thursday because the director is ill."
        ru = "Совещание перенесли на четверг, потому что директор заболел."
        other = "Свёклу натереть и тушить 15 минут с ложкой уксуса."
        ve, vr, vo = embed(c, url, [en, ru, other])
        print(f"cosine: translation pair {cos(ve, vr):.3f}, unrelated {cos(ve, vo):.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
