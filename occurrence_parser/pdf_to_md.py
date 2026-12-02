"""Fast fallback PDF -> Markdown converter (PyMuPDF, no OCR).

This is the quick fallback used when Marker is unavailable and for tests.  It
is intentionally not a universal PDF converter: scanned pages still need OCR,
and complex tables remain fragile.  For the three bundled papers the
recommended input is the Markdown in ``data/hasil convert md`` /
``pythonOnly/*/paper.md``; the adapters were tuned against that text.

The primary converter lives in :mod:`occurrence_parser.marker_to_md` and is
slow but much better at layout, headings, and broken font mappings.

What this module does handle:

* two-column pages (read left column, then right column);
* running heads / footers repeated across pages;
* words hyphenated across line breaks;
* ligatures and full-width characters.

Dependency: PyMuPDF (``pip install pymupdf``).  It is imported lazily so the
rest of the toolkit and the tests work without it.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any

from .cleaning import dehyphenate


class MissingDependencyError(RuntimeError):
    """Raised when PyMuPDF is not installed."""


@dataclass
class ConversionResult:
    markdown: str
    pages: int
    warnings: list[str]


@dataclass(frozen=True)
class _Block:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


def is_available() -> bool:
    return _import_pymupdf() is not None


def _import_pymupdf() -> Any | None:
    try:
        import pymupdf  # type: ignore[import-not-found]

        return pymupdf
    except ImportError:
        try:
            import fitz  # type: ignore[import-not-found]

            return fitz
        except ImportError:
            return None


def _line_key(line: str) -> str:
    return re.sub(r"\d+", "#", line.strip().casefold())


def _collect_repeated_lines(
    page_blocks: list[list[_Block]],
    page_heights: list[float],
    *,
    min_pages: int = 3,
    page_ratio: float = 0.4,
) -> set[str]:
    occurrences: dict[str, set[int]] = defaultdict(set)
    for page_index, blocks in enumerate(page_blocks):
        height = page_heights[page_index]
        for block in blocks:
            if block.y1 > height * 0.08 and block.y0 < height * 0.92:
                continue
            for line in block.text.splitlines():
                key = _line_key(line)
                if len(key) >= 4:
                    occurrences[key].add(page_index)

    if not page_blocks:
        return set()
    threshold = max(min_pages, int(len(page_blocks) * page_ratio))
    return {
        key for key, seen_on in occurrences.items() if len(seen_on) >= threshold
    }


def _is_two_column(blocks: list[_Block], width: float) -> bool:
    if len(blocks) < 6:
        return False
    middle = width / 2
    left = [b for b in blocks if b.x1 <= middle + 10]
    right = [b for b in blocks if b.x0 >= middle - 10]
    crossing = [
        b for b in blocks if b.x0 < middle - 10 and b.x1 > middle + 10
    ]
    side_blocks = len(left) + len(right)
    return (
        len(left) >= 2
        and len(right) >= 2
        and len(crossing) <= max(1, 0.25 * side_blocks)
    )


def _order_blocks(blocks: list[_Block], width: float) -> list[_Block]:
    """Sort by reading order, including left-column-before-right-column."""
    if not _is_two_column(blocks, width):
        return sorted(blocks, key=lambda b: (round(b.y0, 1), b.x0))

    middle = width / 2
    crossing = [
        b for b in blocks if b.x0 < middle - 10 and b.x1 > middle + 10
    ]
    column_blocks = [b for b in blocks if b not in crossing]

    left = sorted(
        [b for b in column_blocks if b.x0 < middle],
        key=lambda b: (round(b.y0, 1), b.x0),
    )
    right = sorted(
        [b for b in column_blocks if b.x0 >= middle],
        key=lambda b: (round(b.y0, 1), b.x0),
    )
    if not left or not right:
        return sorted(blocks, key=lambda b: (round(b.y0, 1), b.x0))

    column_top = min(b.y0 for b in left + right)
    column_bottom = max(b.y1 for b in left + right)

    above = sorted(
        [b for b in crossing if b.y1 <= column_top + 20],
        key=lambda b: (round(b.y0, 1), b.x0),
    )
    below = sorted(
        [b for b in crossing if b.y0 >= column_bottom - 20],
        key=lambda b: (round(b.y0, 1), b.x0),
    )
    middle_full = sorted(
        [b for b in crossing if b not in above and b not in below],
        key=lambda b: (round(b.y0, 1), b.x0),
    )

    return above + left + middle_full + right + below


def _is_tabular(blocks: list[_Block]) -> bool:
    """Guess whether a page is a multi-column table (e.g. Pfeiffer Appendix 1).

    Tables in these papers have at least three stable left edges and mostly
    short cells.  Prose pages have one or two edges (single/two-column text).
    """
    if len(blocks) < 8:
        return False

    edges = sorted(block.x0 for block in blocks)
    clusters: list[int] = []
    for x in edges:
        if not clusters or x - clusters[-1] > 14:
            clusters.append(x)

    counts = []
    for edge in clusters:
        counts.append(sum(1 for block in blocks if abs(block.x0 - edge) <= 14))
    strong_edges = sum(1 for count in counts if count >= 4)

    short_cells = sum(1 for block in blocks if len(block.text) <= 120)
    return strong_edges >= 3 and short_cells / len(blocks) >= 0.5


def _render_table(blocks: list[_Block]) -> str:
    """Join cells that share a vertical position into one line per table row."""
    rows: list[list[_Block]] = []
    for block in sorted(blocks, key=lambda item: (item.y0, item.x0)):
        anchor = None
        for row in rows:
            first = row[0]
            if block.y0 < first.y1 - 2 and block.y1 > first.y0 + 2:
                anchor = row
                break
        if anchor is None:
            rows.append([block])
        else:
            anchor.append(block)

    rows.sort(key=lambda row: (min(item.y0 for item in row), min(item.x0 for item in row)))
    lines: list[str] = []
    for row in rows:
        row.sort(key=lambda item: item.x0)
        line = " ".join(
            re.sub(r"\s+", " ", item.text).strip() for item in row
        ).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _render_page(
    blocks: list[_Block],
    *,
    width: float,
    height: float,
    repeated_lines: set[str],
) -> str:
    kept: list[_Block] = []
    for block in blocks:
        in_margin = block.y1 <= height * 0.08 or block.y0 >= height * 0.92
        if in_margin:
            lines = [
                line
                for line in block.text.splitlines()
                if _line_key(line) not in repeated_lines
            ]
            text = "\n".join(lines).strip()
        else:
            text = block.text.strip()
        # A block is usually a paragraph or one row of a table.  Keeping its
        # internal line breaks makes table cells look like separate records, so
        # join them; block boundaries still become blank lines below.
        text = re.sub(r"\s*\n\s*", " ", text).strip()
        if text:
            kept.append(replace(block, text=text))

    if _is_tabular(kept):
        return _render_table(kept)

    ordered = _order_blocks(kept, width)
    return "\n\n".join(block.text for block in ordered)


def _extract_blocks(page: Any) -> list[_Block]:
    blocks: list[_Block] = []
    for raw in page.get_text("blocks"):
        # (x0, y0, x1, y1, text, block_no, block_type)
        if len(raw) < 7 or raw[6] != 0:
            continue
        text = str(raw[4]).strip()
        if not text:
            continue
        blocks.append(
            _Block(
                x0=float(raw[0]),
                y0=float(raw[1]),
                x1=float(raw[2]),
                y1=float(raw[3]),
                text=text,
            )
        )
    return blocks


def pdf_to_markdown(data: bytes) -> ConversionResult:
    """Convert PDF bytes to Markdown-ish text separated by form feeds."""
    pymupdf = _import_pymupdf()
    if pymupdf is None:
        raise MissingDependencyError(
            "PyMuPDF belum terpasang. Jalankan: pip install pymupdf. "
            "Alternatif: unggah file Markdown hasil konversi."
        )

    document = pymupdf.open(stream=data, filetype="pdf")
    warnings: list[str] = []
    try:
        if document.needs_pass:
            raise ValueError("PDF terkunci dengan password; tidak bisa dibaca.")

        page_blocks: list[list[_Block]] = []
        page_sizes: list[tuple[float, float]] = []
        for page in document:
            page_blocks.append(_extract_blocks(page))
            page_sizes.append((page.rect.width, page.rect.height))

        repeated_lines = _collect_repeated_lines(
            page_blocks, [height for _, height in page_sizes]
        )

        two_column_pages = 0
        pages_markdown: list[str] = []
        for blocks, (width, height) in zip(page_blocks, page_sizes):
            if _is_two_column(blocks, width):
                two_column_pages += 1
            text = _render_page(
                blocks,
                width=width,
                height=height,
                repeated_lines=repeated_lines,
            )
            text = unicodedata.normalize("NFKC", text)
            text = dehyphenate(text)
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            pages_markdown.append(text)

        total_characters = sum(len(page) for page in pages_markdown)
        if total_characters < 100:
            warnings.append(
                "Hampir tidak ada teks yang bisa dipilih. PDF ini kemungkinan "
                "hasil scan dan perlu OCR (misalnya OCRmyPDF/Tesseract)."
            )
        if two_column_pages:
            warnings.append(
                f"{two_column_pages}/{len(page_blocks)} halaman terdeteksi dua "
                "kolom; urutan dibaca kiri lalu kanan."
            )
        if repeated_lines:
            warnings.append(
                f"{len(repeated_lines)} baris header/footer berulang dihapus."
            )
        cid_tokens = len(re.findall(r"\(cid:\d+\)", "\n".join(pages_markdown)))
        if cid_tokens > 20:
            warnings.append(
                f"Ditemukan {cid_tokens} token (cid:...) yang tidak ter-resolve; "
                "hasil konversi mungkin tidak lengkap."
            )

        markdown = "\n\n\f\n\n".join(pages_markdown).strip() + "\n"
        return ConversionResult(
            markdown=markdown, pages=len(page_blocks), warnings=warnings
        )
    finally:
        document.close()
