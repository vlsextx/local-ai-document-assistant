"""S7: characters per bge-m3 token, English and Russian (docs/spike-plan.md).

Usage: uv run python s7_tokens.py [--url URL]
Cuts the Docling Markdown of the sample documents (tmp/s5/) into chunks of a fixed size in
characters, counts their tokens through llama-server, and prints the ratio per language.
"""

import argparse
import re
import statistics
import sys
from pathlib import Path

import httpx

S5 = Path(__file__).resolve().parent.parent / "tmp" / "s5"
TARGET_TOKENS = 400


def chunks(text: str, size: int) -> list[str]:
    text = re.sub(r"\s+", " ", text.replace("<!-- image -->", " "))
    return [text[i:i + size] for i in range(0, len(text) - size, size)]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:9931")
    a = p.parse_args()
    with httpx.Client(timeout=300) as c:
        for lang in ("en", "ru"):
            ratios: list[float] = []
            per_doc: dict[str, float] = {}
            for f in sorted(S5.glob(f"{lang}-*.docling.md")):
                doc_ratios = []
                for ch in chunks(f.read_text(encoding="utf-8"), 1600)[:40]:
                    r = c.post(f"{a.url}/tokenize", json={"model": "bge-m3", "content": ch})
                    r.raise_for_status()
                    doc_ratios.append(len(ch) / len(r.json()["tokens"]))
                ratios += doc_ratios
                per_doc[f.name.split(".")[0]] = round(statistics.median(doc_ratios), 2)
            ratios.sort()
            p5 = ratios[int(len(ratios) * 0.05)]
            print(f"{lang}: {len(ratios)} chunks; chars/token median {statistics.median(ratios):.2f}, "
                  f"min {ratios[0]:.2f}, 5th percentile {p5:.2f} -> chunk of {TARGET_TOKENS} tokens = "
                  f"{int(TARGET_TOKENS * p5)} characters (95 % of chunks fit)")
            print(f"    per document (median): {per_doc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
