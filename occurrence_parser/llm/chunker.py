"""Split Markdown into LLM-sized chunks, preferring species treatments.

Sending a whole paper in one request is expensive, slow and hurts accuracy.
This module reuses :func:`occurrence_parser.structural.segment_treatments` so
each request contains a few complete treatments.  When segmentation finds
nothing (data papers, checklists, scanned text), it falls back to paragraph
blocks and finally to a hard line split, so no input is ever rejected.
"""

from __future__ import annotations

import re

from ..structural import segment_treatments

#: Chunks that only contain back matter are dropped: they are long, cheap to
#: skip, and are a common source of hallucinated records.
_BACKMATTER_RE = re.compile(
    r"^\s*(?:references|literature cited|bibliography|acknowledge?ments?|"
    r"funding|conflict of interest|data availability|author contributions)\b",
    re.IGNORECASE,
)


def build_chunks(markdown: str, max_chars: int = 12000) -> list[str]:
    """Return chunks of at most ``max_chars`` characters, in document order."""
    text = (markdown or "").strip()
    if not text:
        return []
    if max_chars <= 0:
        max_chars = 12000

    treatments = segment_treatments(text)
    if treatments:
        blocks = [_treatment_text(treatment) for treatment in treatments]
        return _pack(blocks, max_chars)

    blocks = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    return _pack(blocks, max_chars)


def _treatment_text(treatment) -> str:
    heading = " ".join(
        part for part in (treatment.name, treatment.authorship) if part
    ).strip()
    body = "\n".join(treatment.lines).strip()
    return f"{heading}\n{body}".strip()


def _pack(blocks: list[str], max_chars: int) -> list[str]:
    """Greedily group blocks, then split any block that is still too large."""
    chunks: list[str] = []
    buffer: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal buffer, size
        if buffer:
            chunks.append("\n\n".join(buffer).strip())
            buffer = []
            size = 0

    for block in blocks:
        for piece in _split_large(block, max_chars):
            if _BACKMATTER_RE.match(piece):
                continue
            extra = len(piece) + (2 if buffer else 0)
            if buffer and size + extra > max_chars:
                flush()
            buffer.append(piece)
            size += extra

    flush()
    return [chunk for chunk in chunks if chunk]


def _split_large(block: str, max_chars: int) -> list[str]:
    if len(block) <= max_chars:
        return [block]

    pieces: list[str] = []
    current: list[str] = []
    size = 0
    for line in block.splitlines():
        if size + len(line) + 1 > max_chars and current:
            pieces.append("\n".join(current).strip())
            current = []
            size = 0
        current.append(line)
        size += len(line) + 1
    if current:
        pieces.append("\n".join(current).strip())
    return [piece for piece in pieces if piece]


__all__ = ["build_chunks"]
