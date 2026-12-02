"""De-duplicate and identify validated LLM rows.

Kept separate from :mod:`occurrence_parser.llm.fallback` so the web API can run
the exact same post-processing on rows produced in the browser.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def deduplicate(records: Iterable[Mapping[str, str]]) -> tuple[list[dict[str, str]], int]:
    """Drop rows that describe the same specimen lot.

    The key mirrors the columns that define one occurrence.  The first row wins
    so document order is preserved.
    """
    seen: set[tuple[str, ...]] = set()
    unique: list[dict[str, str]] = []
    duplicates = 0

    for record in records:
        key = (
            str(record.get("scientificName", "")).casefold(),
            str(record.get("locality", "")).casefold(),
            str(record.get("verbatimLocality", "")).casefold(),
            str(record.get("date", "")),
            str(record.get("recordedBy", "")).casefold(),
            str(record.get("typeStatus", "")).casefold(),
            str(record.get("individualCount", "")),
        )
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(dict(record))

    return unique, duplicates


def assign_ids(records: list[dict[str, str]], prefix: str = "LLM") -> None:
    """Give every row a stable identifier (in place)."""
    for index, record in enumerate(records, start=1):
        record["occurrenceID"] = f"{prefix}-{index:04d}"


def finalize(
    records: Iterable[Mapping[str, str]], prefix: str = "LLM"
) -> tuple[list[dict[str, str]], int]:
    """Deduplicate and assign IDs to already-validated records."""
    unique, duplicates = deduplicate(records)
    assign_ids(unique, prefix)
    return unique, duplicates


__all__ = ["assign_ids", "deduplicate", "finalize"]
