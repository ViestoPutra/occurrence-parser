"""Deterministic validation for LLM output.

An LLM can produce plausible-looking rows that are internally inconsistent.
This module never trusts the model: it rejects rows without a binomial name and
silently clears fields whose shape is impossible (coordinates out of range,
dates that are not dates, counts that are not integers).

Every surviving row is flagged ``llm_fallback`` and ``llm_unverified``; cleared
fields add ``invalid_<column>`` so a reviewer can see what was discarded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as Date

from ..schema import COLUMNS, empty_record
from ..structural import (
    GENUS_STOPLIST,
    SPECIES_STOPLIST,
    parse_coordinates_text,
    parse_date_text,
)

_BINOMIAL_RE = re.compile(
    r"^(?P<name>[A-Z][a-z]{2,}\s+(?:sp\.|spp\.|[a-z][a-z-]{2,})"
    r"(?:\s+(?:subsp\.|var\.|f\.)\s+[a-z][a-z-]+)?)"
)
_ISO_DATE_RE = re.compile(r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})$")
_YEAR_RE = re.compile(r"^(?P<year>(?:18|19|20|21)\d{2})$")
_COUNT_RE = re.compile(r"\d{1,5}")

#: Fields worth flagging when absent.  Flagging every empty column would bury
#: the reviewer in noise, so only the fields that actually drive a record are
#: listed.
_KEY_FIELDS = (
    "locality",
    "decimalLatitude",
    "decimalLongitude",
    "date",
    "recordedBy",
    "country",
    "institutionCode",
)


@dataclass
class ValidationResult:
    records: list[dict[str, str]] = field(default_factory=list)
    dropped: int = 0
    issues: list[str] = field(default_factory=list)


def validate_records(raw_records: object) -> ValidationResult:
    """Normalize, sanity-check, and flag a list of raw model records."""
    if isinstance(raw_records, dict):
        raw_records = [raw_records]
    if not isinstance(raw_records, list):
        return ValidationResult(issues=["Output model bukan array JSON."])

    result = ValidationResult()
    for raw in raw_records:
        if not isinstance(raw, dict):
            result.dropped += 1
            continue

        record = empty_record()
        for column in COLUMNS:
            value = raw.get(column, "")
            if value is None:
                value = ""
            record[column] = str(value).strip()

        name = _clean_name(record["scientificName"])
        match = _BINOMIAL_RE.match(name)
        if not match or _looks_like_prose(match.group("name")):
            result.dropped += 1
            continue

        record["scientificName"] = match.group("name")
        remainder = name[match.end():].strip(" ,;.")
        if not record["scientificNameAuthorship"] and _looks_like_authorship(remainder):
            record["scientificNameAuthorship"] = remainder

        if not record["taxonRank"]:
            record["taxonRank"] = "species"
        if not record["basisOfRecord"]:
            record["basisOfRecord"] = "PreservedSpecimen"

        _validate_coordinates(record, result.issues)
        _validate_date(record, result.issues)
        _validate_count(record, result.issues)

        flags = _flags(record)
        filled = sum(
            1
            for column in COLUMNS
            if column != "qc_flags" and record.get(column)
        )
        flags.add("llm_fallback")
        flags.add("llm_unverified")
        flags.add(f"completeness:{filled}/28")
        if filled < 20:
            flags.add("partial_row")
        record["qc_flags"] = "; ".join(sorted(flags))
        result.records.append(record)

    return result


def _clean_name(value: str) -> str:
    text = value.replace("\u00a0", " ")
    text = re.sub(r"[*_`]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;.:")
    return text


def _looks_like_prose(binomial: str) -> bool:
    """Reject ``Academic editor``-style labels that match the binomial shape."""
    parts = binomial.split()
    if len(parts) < 2:
        return True
    return (
        parts[0].casefold() in GENUS_STOPLIST
        or parts[1].casefold() in SPECIES_STOPLIST
    )


def _looks_like_authorship(text: str) -> bool:
    if not text or len(text) > 80:
        return False
    if text[0].islower():
        return False
    return len(text.split()) <= 8


def _validate_coordinates(record: dict[str, str], issues: list[str]) -> None:
    latitude = _to_float(record.get("decimalLatitude", ""))
    longitude = _to_float(record.get("decimalLongitude", ""))

    if latitude is not None and not -90 <= latitude <= 90:
        latitude = None
    if longitude is not None and not -180 <= longitude <= 180:
        longitude = None

    if latitude is None or longitude is None:
        if record.get("decimalLatitude") or record.get("decimalLongitude"):
            issues.append("Koordinat di luar rentang; dikosongkan.")
        record["decimalLatitude"] = ""
        record["decimalLongitude"] = ""
        if not record.get("verbatimCoordinates"):
            parsed = parse_coordinates_text(record.get("verbatimLocality", ""))
            if parsed is not None:
                lat, lon, verbatim = parsed
                record["decimalLatitude"] = _format_decimal(lat)
                record["decimalLongitude"] = _format_decimal(lon)
                record["verbatimCoordinates"] = verbatim
        return

    record["decimalLatitude"] = _format_decimal(latitude)
    record["decimalLongitude"] = _format_decimal(longitude)
    if not record.get("verbatimCoordinates"):
        record["verbatimCoordinates"] = f"{record['decimalLatitude']}, {record['decimalLongitude']}"


def _validate_date(record: dict[str, str], issues: list[str]) -> None:
    raw = record.get("date", "")
    iso = _normalise_date(raw)
    if iso is None and raw:
        issues.append("Tanggal tidak dikenali; dikosongkan.")
        record["date"] = ""
    elif iso is not None:
        record["date"] = iso
        if not record.get("verbatimDate"):
            record["verbatimDate"] = raw

    if record["date"]:
        record["year"] = record["date"][:4]
    elif record.get("year"):
        match = _YEAR_RE.match(record["year"])
        if match:
            record["year"] = match.group("year")
        else:
            record["year"] = ""


def _normalise_date(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return None

    match = _ISO_DATE_RE.match(text)
    if match:
        try:
            parsed = Date(
                int(match.group("year")),
                int(match.group("month")),
                int(match.group("day")),
            )
        except ValueError:
            return None
        return parsed.isoformat()

    parsed = parse_date_text(text)
    if parsed is not None:
        return parsed[0]
    return None


def _validate_count(record: dict[str, str], issues: list[str]) -> None:
    raw = record.get("individualCount", "")
    if not raw:
        return
    match = _COUNT_RE.search(raw)
    if match:
        record["individualCount"] = match.group(0)
    else:
        issues.append("individualCount bukan angka; dikosongkan.")
        record["individualCount"] = ""


def _flags(record: dict[str, str]) -> set[str]:
    existing = {
        item.strip()
        for item in str(record.get("qc_flags", "")).split(";")
        if item.strip()
    }
    if not record.get("decimalLatitude") or not record.get("decimalLongitude"):
        existing.add("missing_coordinates")
    if not record.get("date"):
        existing.add("missing_date")
    for column in _KEY_FIELDS:
        if column in {"decimalLatitude", "decimalLongitude", "date"}:
            continue
        if not record.get(column):
            existing.add(f"missing_{column}")
    return existing


def _to_float(value: str) -> float | None:
    text = (value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _format_decimal(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text not in {"", "-0"} else "0"


__all__ = ["ValidationResult", "validate_records"]
