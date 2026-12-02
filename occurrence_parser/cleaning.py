"""Conservative text cleaning for Markdown that came from a PDF.

The legacy parsers already do format-specific cleaning.  This module only
performs operations that are safe for every format: unify line endings,
normalize compatibility characters, remove repeated running heads/footers when
page breaks are available, and de-hyphenate words split across lines.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict


def normalize_unicode(text: str) -> str:
    """NFKC fixes ligatures (ﬁ -> fi) and full-width characters."""
    return unicodedata.normalize("NFKC", text)


def dehyphenate(text: str) -> str:
    """Join ``spe-\ncies`` without touching ranges such as ``1980-1990``."""
    return re.sub(r"(?<=[a-z])-[ \t]*\n(?=[a-z])", "", text)


def _line_key(line: str) -> str:
    """Ignore page numbers when comparing running heads."""
    return re.sub(r"\d+", "#", line.strip().casefold())


def strip_repeated_lines(
    text: str, *, min_pages: int = 3, page_ratio: float = 0.4
) -> str:
    """Remove lines that repeat in the first/last lines of many pages.

    Requires form-feed page separators (``\\f``).  When the input has no page
    breaks it is returned unchanged.  Only the first two and last two non-blank
    lines of each page are considered, so repeated body labels such as
    ``MATERIAL.`` are not removed.
    """
    pages = text.split("\f")
    if len(pages) < min_pages:
        return text

    occurrences: dict[str, set[int]] = defaultdict(set)
    for page_index, page in enumerate(pages):
        lines = [line for line in page.splitlines() if line.strip()]
        if not lines:
            continue
        for line in lines[:2] + lines[-2:]:
            key = _line_key(line)
            if len(key) >= 4:
                occurrences[key].add(page_index)

    threshold = max(min_pages, int(len(pages) * page_ratio))
    repeated = {key for key, pages_seen in occurrences.items() if len(pages_seen) >= threshold}
    if not repeated:
        return text

    cleaned_pages: list[str] = []
    for page in pages:
        kept = [
            line
            for line in page.splitlines()
            if _line_key(line) not in repeated
        ]
        cleaned_pages.append("\n".join(kept))
    return "\f".join(cleaned_pages)


def clean_markdown(
    text: str,
    *,
    remove_repeated_lines: bool = True,
) -> str:
    """Apply the safe cleaning steps in a predictable order."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = normalize_unicode(text)
    if remove_repeated_lines:
        text = strip_repeated_lines(text)
    text = dehyphenate(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"
