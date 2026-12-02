"""S4: LanceDB retrieval at the design point (docs/spike-plan.md).

Usage: uv run python s4_lancedb.py [--rows N] [--rebuild] [--url URL]
Builds tmp/s4/db (about 300k rows), then measures full-text, vector and hybrid search.
Real embeddings (llama-server, bge-m3) for a small part; random vectors and generated text for the rest.
"""

import argparse
import random
import re
import shutil
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import lancedb
import numpy as np
import pyarrow as pa
import Stemmer

from s2_agent import FILLER_SENTENCES
from s2_corpus import FRAGMENTS, TASKS
from s3_passages import EN_PASSAGES, EN_QUERIES, RU_PASSAGES, RU_QUERIES

ROOT = Path(__file__).resolve().parent.parent / "tmp" / "s4"
DIM = 1024
LOCATIONS = ["how-to", "journal", "papers", "recipes", "manuals", "specs", "books", "notes"]

RU_STEM = Stemmer.Stemmer("russian")
EN_STEM = Stemmer.Stemmer("english")
WORD = re.compile(r"\w+")
CYRILLIC = re.compile(r"[а-я]")


def stem_text(text: str) -> str:
    """Normalize and stem: lower case, ё → е, each word by its alphabet (ADR-0003)."""
    out = []
    for w in WORD.findall(text.lower().replace("ё", "е")):
        out.append(RU_STEM.stemWord(w) if CYRILLIC.search(w) else EN_STEM.stemWord(w))
    return " ".join(out)


# ---- data ------------------------------------------------------------------

def pseudo_vocab(n: int, seed: int) -> list[str]:
    """Made-up words in Latin and Cyrillic, so generated text never matches the real passages."""
    rnd = random.Random(seed)
    lat, cyr = "bdfgklmnprstvz", "бвгдзклмнпрстф"
    vow_l, vow_c = "aeiou", "аеиоуя"
    words = set()
    while len(words) < n:
        cons, vows = (lat, vow_l) if rnd.random() < 0.5 else (cyr, vow_c)
        words.add("".join(rnd.choice(cons) + rnd.choice(vows) for _ in range(rnd.randint(2, 5))))
    return sorted(words)


def generated_batch(start: int, n: int, vocab: list[str], vstems: list[str], rng: np.random.Generator) -> pa.Table:
    # Zipf-like word frequencies, ~230 words (~1,600 characters) per chunk.
    ranks = np.minimum(rng.zipf(1.2, size=(n, 230)), len(vocab)) - 1
    texts = [" ".join(vocab[i] for i in row) for row in ranks]
    stems = [" ".join(vstems[i] for i in row) for row in ranks]
    vecs = rng.standard_normal((n, DIM), dtype=np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    return make_table([f"g{start + i}" for i in range(n)], texts, stems, vecs, rng)


def make_table(ids: list[str], texts: list[str], stems: list[str], vecs: np.ndarray,
               rng: np.random.Generator) -> pa.Table:
    n = len(ids)
    days = rng.integers(0, 365 * 5, size=n)
    return pa.table({
        "id": ids,
        "text": texts,
        "text_stem": stems,
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(vecs.reshape(-1), pa.float32()), DIM),
        "location": [LOCATIONS[i] for i in rng.integers(0, len(LOCATIONS), size=n)],
        "date": pa.array(np.datetime64("2021-01-01") + days.astype("timedelta64[D]")).cast(pa.date32()),
    })


def embed(c: httpx.Client, url: str, texts: list[str]) -> np.ndarray:
    out = []
    for i in range(0, len(texts), 32):
        r = c.post(f"{url}/v1/embeddings", json={"model": "bge-m3", "input": texts[i:i + 32]})
        r.raise_for_status()
        out += [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    return np.array(out, dtype=np.float32)


def real_rows(c: httpx.Client, url: str, n_extra: int) -> tuple[list[str], list[str]]:
    """Passages and fragments (with their own ids) plus chunks built from real sentences."""
    ids = [f"en{i}" for i in range(len(EN_PASSAGES))] + [f"ru{i}" for i in range(len(RU_PASSAGES))]
    texts = EN_PASSAGES + RU_PASSAGES
    ids += [f.id for f in FRAGMENTS]
    texts += [f.text for f in FRAGMENTS]
    rnd = random.Random(7)
    pool = FILLER_SENTENCES + [f.text for f in FRAGMENTS]
    for i in range(n_extra):
        ids.append(f"r{i}")
        texts.append(" ".join(rnd.sample(pool, 6)))
    return ids, texts


# ---- measurements ------------------------------------------------------------

def timed(fn: Callable[[], Any], runs: list[float]) -> Any:
    t = time.perf_counter()
    result = fn()
    runs.append((time.perf_counter() - t) * 1000)
    return result


def pct(runs: list[float]) -> str:
    s = sorted(runs)
    return f"p50 {statistics.median(s):6.1f} ms, p95 {s[int(len(s) * 0.95) - 1]:6.1f} ms"


def rrf(*rankings: list[str], k: int = 60) -> list[str]:
    score: dict[str, float] = {}
    for ranking in rankings:
        for pos, rid in enumerate(ranking):
            score[rid] = score.get(rid, 0.0) + 1.0 / (k + pos + 1)
    return sorted(score, key=lambda r: -score[r])


def ids_of(rows: list[dict[str, Any]]) -> list[str]:
    return [r["id"] for r in rows]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--rows", type=int, default=300_000)
    p.add_argument("--real", type=int, default=2_000)
    p.add_argument("--rebuild", action="store_true")
    p.add_argument("--url", default="http://127.0.0.1:9931")
    a = p.parse_args()
    db_path = ROOT / "db"
    client = httpx.Client(timeout=600)

    if a.rebuild and db_path.exists():
        shutil.rmtree(db_path)
    db = lancedb.connect(db_path)
    rng = np.random.default_rng(42)

    if "chunks" not in db.table_names():
        t0 = time.perf_counter()
        ids, texts = real_rows(client, a.url, a.real)
        vecs = embed(client, a.url, texts)
        print(f"real rows: {len(ids)} embedded in {time.perf_counter() - t0:.0f} s", flush=True)
        tbl = db.create_table("chunks", make_table(ids, texts, [stem_text(t) for t in texts], vecs, rng))
        vocab = pseudo_vocab(50_000, 1)
        vstems = [stem_text(w) or w for w in vocab]
        t0 = time.perf_counter()
        done = len(ids)
        while done < a.rows:
            n = min(20_000, a.rows - done)
            tbl.add(generated_batch(done, n, vocab, vstems, rng))
            done += n
        print(f"generated rows written: {time.perf_counter() - t0:.0f} s", flush=True)
        t0 = time.perf_counter()
        tbl.optimize()
        print(f"compaction: {time.perf_counter() - t0:.0f} s", flush=True)
    tbl = db.open_table("chunks")
    print(f"rows: {tbl.count_rows()}", flush=True)

    t0 = time.perf_counter()
    tbl.create_fts_index("text_stem", replace=True, base_tokenizer="whitespace", lower_case=False,
                         stem=False, remove_stop_words=False, ascii_folding=False)
    print(f"FTS index on text_stem: {time.perf_counter() - t0:.0f} s", flush=True)

    questions = RU_QUERIES + EN_QUERIES + [t.question for t in TASKS]
    qvecs = embed(client, a.url, questions)
    qstems = [stem_text(q) for q in questions]

    def fts(i: int, limit: int = 50) -> list[str]:
        return ids_of(tbl.search(qstems[i], query_type="fts", fts_columns="text_stem")
                      .limit(limit).select(["id"]).to_list())

    def vec(i: int, limit: int = 50, where: str | None = None, nprobes: int | None = None,
            refine: int | None = None) -> list[str]:
        q = tbl.search(qvecs[i], vector_column_name="vector").distance_type("cosine").limit(limit).select(["id"])
        if where:
            q = q.where(where, prefilter=True)
        if nprobes:
            q = q.nprobes(nprobes)
        if refine:
            q = q.refine_factor(refine)
        return ids_of(q.to_list())

    def measure(label: str, **kw: Any) -> list[list[str]]:
        runs: list[float] = []
        res = [timed(lambda i=i: vec(i, **kw), runs) for i in range(len(questions))]
        print(f"  {label:40} {pct(runs)}", flush=True)
        return res

    for i in range(3):  # warm-up
        fts(i)
        vec(i)
    print("\nWithout ANN index:")
    runs: list[float] = []
    [timed(lambda i=i: fts(i), runs) for i in range(len(questions))]
    print(f"  {'BM25 top-50':40} {pct(runs)}")
    flat = measure("vector top-50 (flat)")
    measure("vector top-50, location filter", where="location = 'papers'")
    measure("vector top-50, date filter", where="date >= date '2025-01-01'")
    runs = []
    for i in range(len(questions)):
        timed(lambda i=i: rrf(fts(i), vec(i))[:20], runs)
    print(f"  {'hybrid: BM25 + vector + RRF -> top-20':40} {pct(runs)}")

    print("\nStemming (word forms in the query differ from the text):")
    checks = [("пароли рабочей почты", "ru3"), ("зимней шиной", "ru6"), ("огурцов", "ru2"),
              ("варенью", "ru4"), ("командировочного расхода", "ru8"),
              ("renewing passports", "en0"), ("descaling dishwashers", "en1"), ("invoice payments", "en8")]
    for q, target in checks:
        top = ids_of(tbl.search(stem_text(q), query_type="fts", fts_columns="text_stem").limit(5).select(["id"]).to_list())
        print(f"  {q!r:32} -> {target}: {'found, rank ' + str(top.index(target) + 1) if target in top else 'NOT in top-5'}")

    def recall(approx: list[list[str]], k: int = 10) -> float:
        return statistics.mean(len(set(x[:k]) & set(f[:k])) / k for x, f in zip(approx, flat))

    for index_type in ("IVF_PQ", "IVF_HNSW_SQ"):
        t0 = time.perf_counter()
        tbl.create_index(metric="cosine", vector_column_name="vector", index_type=index_type, replace=True)
        print(f"\n{index_type} index: built in {time.perf_counter() - t0:.0f} s", flush=True)
        r = measure("vector top-50 (default)")
        print(f"  recall@10 vs flat: {recall(r):.2f}")
        if index_type == "IVF_PQ":
            r = measure("vector top-50 (nprobes 40, refine 5)", nprobes=40, refine=5)
            print(f"  recall@10 vs flat: {recall(r):.2f}")
        runs = []
        for i in range(len(questions)):
            timed(lambda i=i: rrf(fts(i), vec(i))[:20], runs)
        print(f"  {'hybrid with this index':40} {pct(runs)}")

    print("\nIncremental update:")
    extra_ids, extra_texts = [f"new{i}" for i in range(1000)], ["Совершенно новый документ про квазикристаллы."] * 1000
    vecs = rng.standard_normal((1000, DIM), dtype=np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    t0 = time.perf_counter()
    tbl.add(make_table(extra_ids, extra_texts, [stem_text(t) for t in extra_texts], vecs, rng))
    print(f"  add 1,000 rows: {time.perf_counter() - t0:.1f} s")
    found = tbl.search(stem_text("квазикристаллов"), query_type="fts", fts_columns="text_stem").limit(5).to_list()
    print(f"  full-text search sees new rows before optimize(): {bool(found)}")
    t0 = time.perf_counter()
    tbl.optimize()
    print(f"  optimize(): {time.perf_counter() - t0:.1f} s")
    size = sum(f.stat().st_size for f in db_path.rglob("*") if f.is_file())
    print(f"\nsize on disk: {size / 2**30:.2f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
