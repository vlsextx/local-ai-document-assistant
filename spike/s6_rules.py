"""S6: rules for scanned pages and repeated page headers and footers (docs/spike-plan.md).

Usage: uv run python s6_rules.py
Prints numbers per PDF and the lines the header/footer rule would remove (public documents only).
Creates mixed-scan.pdf: text pages with scanned pages inserted.
"""

import re
import sys
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

DOCS = Path(__file__).resolve().parent.parent / "tmp" / "spike-docs"
MIN_CHARS = 50          # a page with fewer characters has (almost) no text layer
MIN_IMAGE_SHARE = 0.5   # ... and if images cover at least this share of it, it is a scanned page
SCAN_FILE_SHARE = 0.5   # a file is a scan if at least this share of its pages are scanned pages
EDGE_LINES = 3          # header/footer candidates: first and last lines of a page
REPEAT_SHARE = 0.5      # a candidate repeated on at least this share of pages is a header/footer
MIN_PAGES = 4


def image_share(page: pdfium.PdfPage) -> float:
    w, h = page.get_size()
    area = 0.0
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = obj.get_bounds()
        area += max(0.0, right - left) * max(0.0, top - bottom)
    return min(1.0, area / (w * h))


def page_info(path: Path) -> list[tuple[int, float, list[str]]]:
    pdf = pdfium.PdfDocument(path)
    out = []
    for page in pdf:
        text = page.get_textpage().get_text_bounded()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        out.append((len(text.strip()), image_share(page), lines))
    return out


def norm_line(line: str) -> str:
    return re.sub(r"\d+", "#", line.lower())


def headers_footers(info: list[tuple[int, float, list[str]]]) -> set[str]:
    pages = [lines for _, _, lines in info if lines]
    if len(pages) < MIN_PAGES:
        return set()
    seen: Counter[str] = Counter()
    for lines in pages:
        seen.update({norm_line(ln) for ln in lines[:EDGE_LINES] + lines[-EDGE_LINES:]})
    return {ln for ln, n in seen.items() if n >= REPEAT_SHARE * len(pages)}


def make_mixed(dst: Path) -> None:
    text = pdfium.PdfDocument(DOCS / "en-nist-sp800-63b-4.pdf")
    scan = pdfium.PdfDocument(DOCS / "scan-ru-un.pdf")
    out = pdfium.PdfDocument.new()
    out.import_pages(text, list(range(10, 20)))
    out.import_pages(scan, [0, 1, 2], index=3)
    out.save(dst)


def main() -> int:
    mixed = DOCS / "mixed-scan.pdf"
    if not mixed.exists():
        make_mixed(mixed)
    print(f"{'file':40} {'pages':>5} {'no-text':>7} {'scanned':>7} {'verdict':>8}   no-text pages at <20/<50/<100 chars")
    removed: dict[str, set[str]] = {}
    for f in sorted(DOCS.glob("*.pdf")):
        info = page_info(f)
        no_text = [i for i, (c, _, _) in enumerate(info) if c < MIN_CHARS]
        scanned = [i for i in no_text if info[i][1] >= MIN_IMAGE_SHARE]
        verdict = "SCAN" if len(scanned) >= SCAN_FILE_SHARE * len(info) else ("partial" if scanned else "text")
        thresholds = "/".join(str(sum(1 for c, _, _ in info if c < t)) for t in (20, 50, 100))
        pages_note = f" scanned pages: {[i + 1 for i in scanned][:12]}" if verdict == "partial" else ""
        print(f"{f.name[:40]:40} {len(info):5} {len(no_text):7} {len(scanned):7} {verdict:>8}   {thresholds}{pages_note}")
        removed[f.name] = headers_footers(info)
    print("\nHeader/footer rule: repeated edge lines (digits shown as #)")
    for name, lines in removed.items():
        if lines:
            shown = sorted(lines, key=len)[:6]
            print(f"  {name[:40]:40} {len(lines):3} lines, e.g. {shown}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
