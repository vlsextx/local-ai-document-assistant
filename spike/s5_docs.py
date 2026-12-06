"""S5/S6: sample document stats and synthetic scans (docs/spike-plan.md).

Usage: uv run python s5_docs.py [DIR]
Prints only numbers per PDF: pages, characters per page, share of Cyrillic letters.
Creates scan-*.pdf files (pages rendered to images, no text layer) for the scan check.
"""

import re
import statistics
import sys
from pathlib import Path

import pypdfium2 as pdfium

DOCS = Path(__file__).resolve().parent.parent / "tmp" / "spike-docs"


def page_chars(pdf: pdfium.PdfDocument) -> list[int]:
    out = []
    for page in pdf:
        out.append(len(page.get_textpage().get_text_bounded().strip()))
    return out


def make_scan(src: Path, dst: Path, pages: int) -> None:
    pdf = pdfium.PdfDocument(src)
    images = [pdf[i].render(scale=150 / 72).to_pil().convert("L") for i in range(min(pages, len(pdf)))]
    images[0].save(dst, save_all=True, append_images=images[1:], resolution=150)


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS
    for src, dst, n in (("en-nist-sp800-63b-4.pdf", "scan-en-nist.pdf", 6),
                        ("ru-un-a-79-1.pdf", "scan-ru-un.pdf", 6)):
        if (root / src).exists() and not (root / dst).exists():
            make_scan(root / src, root / dst, n)
    print(f"{'file':42} {'pages':>5} {'chars/page min/median':>22} {'pages<50 chars':>15} {'cyrillic':>8}")
    for f in sorted(root.glob("*.pdf")):
        pdf = pdfium.PdfDocument(f)
        chars = page_chars(pdf)
        text = "".join(p.get_textpage().get_text_bounded() for p in pdf)
        letters = re.findall(r"[^\W\d_]", text)
        cyr = sum(1 for c in letters if "Ѐ" <= c <= "ӿ")
        low = sum(1 for c in chars if c < 50)
        print(f"{f.name:42} {len(chars):5} {min(chars):10} / {statistics.median(chars):8.0f} "
              f"{low:8} ({low / len(chars):4.0%}) {cyr / max(1, len(letters)):8.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
