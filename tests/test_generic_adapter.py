"""Tests for the generic fallback adapter."""

from __future__ import annotations

from occurrence_parser.adapters.generic import normalize_material_labels
from occurrence_parser.pipeline import run_pipeline

SAMPLE = """# A paper with a different layout

## Aus bus Smith, 2020

Diagnosis. A small species.

Material examined. INDONESIA: Bali, Ubud, 12.345 S, 98.765 E,
12.iii.2010, leg. A. Collector (MZB).

## Aus cus Dee, 2021

Specimens studied: MALAYSIA: Sabah, Mount Kinabalu, 1500 m,
3.iv.2012, leg. B. Collector (BMNH).
"""


def test_label_normalization_covers_common_variants() -> None:
    text = "\n".join(
        [
            "MATERIAL. 4 males",
            "Material examined: Bali",
            "Specimens studied \u2014 Lombok",
            "Collection data: Sumatra",
            "COMPARATIVE MATERIAL. do not touch",
        ]
    )

    normalized = normalize_material_labels(text)

    assert normalized.count("Examined Material. ") == 4
    assert "COMPARATIVE MATERIAL. do not touch" in normalized


def test_generic_adapter_parses_alternative_labels() -> None:
    result = run_pipeline(SAMPLE, source_name="new-paper.md")

    assert result.adapter_id == "generic"
    assert len(result.records) == 2
    assert {record["scientificName"] for record in result.records} == {
        "Aus bus",
        "Aus cus",
    }
    for record in result.records:
        assert "generic_adapter" in record["qc_flags"]
        assert "unverified_format" in record["qc_flags"]
    assert any("adapter generik" in warning.casefold() for warning in result.warnings)


def test_generic_adapter_is_available_but_specific_adapter_wins() -> None:
    from occurrence_parser.config import PROJECT_ROOT

    markdown = (
        PROJECT_ROOT / "pythonOnly" / "proszynki" / "paper.md"
    ).read_text(encoding="utf-8-sig")
    result = run_pipeline(markdown, source_name="proszynski.md")

    assert result.adapter_id == "proszynski"
    assert len(result.records) == 61
