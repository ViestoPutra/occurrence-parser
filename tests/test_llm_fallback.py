"""Tests for the optional Gemini fallback (no network access)."""

from __future__ import annotations

from pathlib import Path

import pytest

from occurrence_parser.llm import GeminiError, GeminiModel
from occurrence_parser.llm.chunker import build_chunks
from occurrence_parser.llm.fallback import LLMResult, run_llm_fallback
from occurrence_parser.llm.validate import validate_records
from occurrence_parser.pipeline import run_pipeline

PAPER = """## Aus bus Smith, 2020

Type: INDONESIA. Bali, Ubud, 12.3 S, 98.7 E, 12.iii.2010,
leg. A. Collector (MZB).

## Aus cus Dee, 2021

Specimens studied: MALAYSIA. Sabah, 3.4 N, 118.1 E, 3.iv.2012,
leg. B. Collector (BMNH).
"""


class FakeClient:
    """Stand-in for :class:`occurrence_parser.llm.gemini.GeminiClient`."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[str] = []
        self.kwargs: list[dict] = []

    def list_models(self) -> list[GeminiModel]:
        return [GeminiModel("fake/model", methods=("generateContent",))]

    def generate(self, prompt: str, **kwargs) -> str:
        self.calls.append(prompt)
        self.kwargs.append(kwargs)
        if not self.answers:
            raise GeminiError("no more fake answers")
        return self.answers.pop(0)


def test_chunker_splits_per_treatment() -> None:
    chunks = build_chunks(PAPER, max_chars=150)

    assert len(chunks) == 2
    assert "Aus bus" in chunks[0]
    assert "Aus cus" in chunks[1]


def test_validator_normalises_fields_and_flags_rows() -> None:
    result = validate_records(
        [
            {
                "scientificName": "*Aus bus* Smith, 2020",
                "decimalLatitude": "-8.5",
                "decimalLongitude": "115.2",
                "date": "12.iii.2010",
                "individualCount": "2 specimens",
                "locality": "Bali",
            }
        ]
    )

    assert len(result.records) == 1
    record = result.records[0]
    assert record["scientificName"] == "Aus bus"
    assert record["scientificNameAuthorship"] == "Smith, 2020"
    assert record["date"] == "2010-03-12"
    assert record["year"] == "2010"
    assert record["individualCount"] == "2"
    assert "llm_unverified" in record["qc_flags"]
    assert "llm_fallback" in record["qc_flags"]


def test_validator_rejects_non_binomial_and_bad_coordinates() -> None:
    result = validate_records(
        [
            {"scientificName": "Academic editor"},
            {"scientificName": "Aus bus", "decimalLatitude": "999", "decimalLongitude": "0"},
        ]
    )

    assert result.dropped == 1
    assert len(result.records) == 1
    assert result.records[0]["decimalLatitude"] == ""
    assert result.records[0]["decimalLongitude"] == ""


def test_fallback_returns_validated_rows(tmp_path: Path) -> None:
    client = FakeClient(
        [
            '[{"scientificName": "Aus bus", "locality": "Bali", '
            '"decimalLatitude": "-8.5", "decimalLongitude": "115.2", '
            '"date": "2010-03-12", "recordedBy": "A. Collector"}]'
        ]
    )

    result = run_llm_fallback(
        PAPER,
        client=client,
        model="fake/model",
        enabled=True,
        cache_dir=tmp_path,
        max_chars=2000,
    )

    assert result.used is True
    assert result.model == "fake/model"
    assert len(result.records) == 1
    assert result.records[0]["occurrenceID"] == "LLM-0001"
    assert "llm_unverified" in result.records[0]["qc_flags"]
    # The structured-output contract must reach the client.
    assert client.kwargs[0]["response_schema"]["type"] == "ARRAY"
    assert client.kwargs[0]["system_instruction"]


def test_fallback_uses_cache_on_second_run(tmp_path: Path) -> None:
    answer = '[{"scientificName": "Aus bus", "locality": "Bali"}]'
    first = FakeClient([answer])
    run_llm_fallback(
        PAPER,
        client=first,
        model="fake/model",
        enabled=True,
        cache_dir=tmp_path,
        max_chars=2000,
    )

    second = FakeClient([])
    result = run_llm_fallback(
        PAPER,
        client=second,
        model="fake/model",
        enabled=True,
        cache_dir=tmp_path,
        max_chars=2000,
    )

    assert result.cached_chunks == result.chunks
    assert second.calls == []
    assert len(result.records) == 1


def test_fallback_survives_invalid_json(tmp_path: Path) -> None:
    client = FakeClient(["not json at all", "still not json"])

    result = run_llm_fallback(
        PAPER,
        client=client,
        model="fake/model",
        enabled=True,
        cache_dir=tmp_path,
        max_chars=2000,
    )

    assert result.records == []
    assert any("JSON" in warning for warning in result.warnings)


def test_fallback_is_disabled_by_default() -> None:
    result = run_llm_fallback(PAPER, enabled=False)

    assert result.used is False
    assert result.records == []
    assert any("nonaktif" in warning.casefold() for warning in result.warnings)


def test_fallback_without_key_reports_clearly() -> None:
    result = run_llm_fallback(PAPER, api_key="", enabled=True)

    assert result.records == []
    assert any("API key" in warning for warning in result.warnings)


def test_pipeline_uses_fallback_only_when_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[str] = []

    def fake_fallback(
        markdown: str, *, source_name: str = "paper.md", **kwargs
    ) -> LLMResult:
        called.append(source_name)
        return LLMResult(
            records=[
                {
                    "scientificName": "Aus bus",
                    "basisOfRecord": "PreservedSpecimen",
                    "locality": "Bali",
                    "qc_flags": "llm_fallback; llm_unverified",
                }
            ],
            warnings=["llm dipakai"],
            model="fake/model",
            used=True,
        )

    monkeypatch.setattr(
        "occurrence_parser.llm.fallback.run_llm_fallback", fake_fallback
    )

    empty = run_pipeline(
        "A paper about boreal lakes. No specimen sections here.",
        source_name="empty.md",
        llm_fallback=True,
    )
    assert empty.adapter_id == "llm"
    assert empty.adapter_name == "AI parser (Gemini)"
    assert empty.llm_used is True
    assert empty.llm_model == "fake/model"
    assert len(empty.records) == 1

    called.clear()
    full = run_pipeline(PAPER, source_name="paper.md", llm_fallback=True)
    assert full.records
    assert full.adapter_id != "llm"
    assert called == []


def test_pipeline_ai_only_uses_gemini_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fallback(markdown: str, **kwargs) -> LLMResult:
        return LLMResult(
            records=[
                {
                    "scientificName": "Aus cus",
                    "basisOfRecord": "PreservedSpecimen",
                    "locality": "Sabah",
                    "qc_flags": "llm_fallback; llm_unverified",
                }
            ],
            warnings=[],
            model="fake/model",
            used=True,
        )

    monkeypatch.setattr(
        "occurrence_parser.llm.fallback.run_llm_fallback", fake_fallback
    )

    result = run_pipeline(PAPER, llm_only=True)

    assert result.adapter_id == "llm"
    assert result.adapter_name == "AI parser (Gemini)"
    assert result.llm_used is True
    assert [row["scientificName"] for row in result.records] == ["Aus cus"]


def test_pipeline_ai_only_falls_back_to_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_fallback(markdown: str, **kwargs) -> LLMResult:
        return LLMResult(records=[], warnings=["kosong"], model="fake/model", used=True)

    monkeypatch.setattr(
        "occurrence_parser.llm.fallback.run_llm_fallback", fake_fallback
    )

    result = run_pipeline(PAPER, llm_only=True)

    assert result.records
    assert result.adapter_id != "llm"
    assert result.llm_used is False
