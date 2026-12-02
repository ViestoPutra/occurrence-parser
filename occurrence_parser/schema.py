"""The single output contract shared by every adapter.

The 29 columns are identical to the ones already produced by the scripts in
``pythonOnly/`` so existing CSV files keep working.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

COLUMNS: tuple[str, ...] = (
    "occurrenceID",
    "basisOfRecord",
    "scientificName",
    "scientificNameAuthorship",
    "taxonRank",
    "typeStatus",
    "typeStatusVerbatim",
    "sex",
    "individualCount",
    "locality",
    "verbatimLocality",
    "decimalLatitude",
    "decimalLongitude",
    "verbatimCoordinates",
    "coordinateUncertaintyInMeters",
    "georeferenceRemarks",
    "date",
    "verbatimDate",
    "year",
    "recordedBy",
    "island",
    "islandGroup",
    "stateProvince",
    "country",
    "countryID",
    "institutionCode",
    "publishedIn",
    "associatedReferences",
    "qc_flags",
)

QC_COLUMN = "qc_flags"
ID_COLUMN = "occurrenceID"


def empty_record() -> dict[str, str]:
    """Return a record with every column present and empty."""
    return {column: "" for column in COLUMNS}


def normalize_record(record: Mapping[str, object]) -> dict[str, str]:
    """Drop unknown columns, fill missing columns, and stringify values.

    Legacy parsers write ``None`` for a few fields.  The UI and the CSV export
    expect plain strings, so the conversion happens at the adapter boundary.
    """
    normalized = empty_record()
    for column in COLUMNS:
        value = record.get(column, "")
        normalized[column] = "" if value is None else str(value).strip()
    return normalized


def normalize_records(records: Iterable[Mapping[str, object]]) -> list[dict[str, str]]:
    return [normalize_record(record) for record in records]
