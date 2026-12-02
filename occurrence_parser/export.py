"""CSV / Markdown export and small review helpers (no pandas dependency)."""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable, Mapping

from .schema import COLUMNS, QC_COLUMN


def records_to_csv_bytes(records: Iterable[Mapping[str, object]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=COLUMNS, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    for record in records:
        writer.writerow({column: record.get(column, "") for column in COLUMNS})
    return buffer.getvalue().encode("utf-8-sig")


def records_to_markdown_bytes(records: Iterable[Mapping[str, object]]) -> bytes:
    lines = [
        "| " + " | ".join(COLUMNS) + " |",
        "| " + " | ".join(["---"] * len(COLUMNS)) + " |",
    ]
    for record in records:
        values = [
            str(record.get(column, "")).replace("|", "/") for column in COLUMNS
        ]
        lines.append("| " + " | ".join(values) + " |")
    return ("\n".join(lines) + "\n").encode("utf-8")


def split_flags(value: object) -> list[str]:
    if value is None:
        return []
    return [item.strip() for item in str(value).split(";") if item.strip()]


def flag_counts(records: Iterable[Mapping[str, object]]) -> list[tuple[str, int]]:
    counter: Counter[str] = Counter()
    for record in records:
        counter.update(split_flags(record.get(QC_COLUMN, "")))
    return counter.most_common()


def is_flagged(record: Mapping[str, object]) -> bool:
    return bool(split_flags(record.get(QC_COLUMN, "")))


def safe_filename_stem(value: str, *, max_length: int = 60) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    return (stem or "occurrences")[:max_length]


__all__ = [
    "flag_counts",
    "is_flagged",
    "records_to_csv_bytes",
    "records_to_markdown_bytes",
    "safe_filename_stem",
    "split_flags",
]
