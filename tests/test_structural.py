"""Tests for the structure-first extractor and the safe fallback chain."""

from __future__ import annotations

from occurrence_parser.pipeline import run_pipeline
from occurrence_parser.structural import extract_records, segment_treatments

NEW_SPECIES = """# A new species

Taxonomic treatment

Pteroceras sakaisambayan Metusala, sp. nov.

Type: INDONESIA. Sumatera, Lampung Province, Tanggamus Regency,
from cultivated material of Lampung origin maintained in a nursery in
Java, RIO 1210 (holotype BO!).

Diagnosis: Very small leaves.

Description: Epiphytic monopodial herb.

Distribution: Unknown.
"""

DATA_PAPER = """Biodiversity Data Journal

Academic editor: Dmitry Schigel

## Received: 04 Nov 2021 | Accepted: 20 Dec 2021

## Abstract

This paper provides current data on the biodiversity of boreal lakes in the
Vologda Region. A total of 6787 occurrences are included in two GBIF datasets.

## Keywords

macrophytes, occurrences, sampling event
"""


def test_sentence_is_not_a_species_heading() -> None:
    text = (
        "Pteroceras is a small genus of epiphytic orchids.\n"
        "Leaves alternate and distichously arranged.\n"
    )

    assert segment_treatments(text) == []


def test_real_heading_is_segmented() -> None:
    treatments = segment_treatments(NEW_SPECIES)

    assert [treatment.name for treatment in treatments] == [
        "Pteroceras sakaisambayan"
    ]
    assert treatments[0].rank == "species"
    assert treatments[0].authorship == "Metusala"


def test_type_label_produces_a_partial_row() -> None:
    records, _warnings = extract_records(NEW_SPECIES)

    assert len(records) == 1
    record = records[0]
    assert record["scientificName"] == "Pteroceras sakaisambayan"
    assert record["scientificNameAuthorship"] == "Metusala"
    assert record["typeStatus"] == "Holotype"
    assert record["typeStatusVerbatim"] == "holotype"
    assert record["individualCount"] == "1"
    assert record["institutionCode"] == "BO"
    assert record["country"] == "Indonesia"
    assert record["countryID"] == "ID"
    assert record["stateProvince"] == "Lampung"
    assert record["island"] == "Sumatera"
    assert record["date"] == ""
    assert record["decimalLatitude"] == ""
    assert "missing_date" in record["qc_flags"]
    assert "missing_coordinates" in record["qc_flags"]


def test_auto_mode_falls_back_when_treatment_adapter_fails() -> None:
    result = run_pipeline(NEW_SPECIES, source_name="new-species.md")

    # The text contains "Taxonomic treatment" and "holotype", so the Hulcr
    # adapter is tried first; its legacy parser cannot read "Type:" and must
    # not abort the run.
    assert result.adapter_id == "generic"
    assert len(result.records) == 1
    assert result.records[0]["scientificName"] == "Pteroceras sakaisambayan"
    assert any("gagal" in warning.casefold() for warning in result.warnings)


def test_data_paper_does_not_invent_rows() -> None:
    result = run_pipeline(DATA_PAPER, source_name="data-paper.md")

    assert result.adapter_id == "manual"
    assert result.records == []


def test_abstract_metadata_is_not_a_species() -> None:
    records, _warnings = extract_records(DATA_PAPER)

    assert records == []
