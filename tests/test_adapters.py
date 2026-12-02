"""Regression tests for detection and the three legacy adapters.

The row counts in ``baselines.json`` are the "known good" answers from the
original manual review.  If a parser or the cleaning step changes a count, the
test fails and forces a deliberate review of the diff.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from occurrence_parser.config import PROJECT_ROOT
from occurrence_parser.pipeline import run_pipeline
from occurrence_parser.registry import detect_adapters
from occurrence_parser.schema import COLUMNS

BASELINES = json.loads(
    (Path(__file__).parent / "baselines.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("case_id", sorted(BASELINES))
def test_detection_finds_expected_adapter(case_id: str) -> None:
    case = BASELINES[case_id]
    source = PROJECT_ROOT / case["source"]
    markdown = source.read_text(encoding="utf-8-sig")

    scored = detect_adapters(markdown)
    assert scored, "detection returned no adapters"
    assert scored[0][0].adapter_id == case["adapter"]
    assert scored[0][1] >= 0.8


@pytest.mark.parametrize("case_id", sorted(BASELINES))
def test_adapter_row_count_matches_baseline(case_id: str) -> None:
    case = BASELINES[case_id]
    source = PROJECT_ROOT / case["source"]
    markdown = source.read_text(encoding="utf-8-sig")

    result = run_pipeline(
        markdown,
        source_name=source.name,
        adapter_id=case["adapter"],
        variant=case["variant"],
    )

    assert len(result.records) == case["rows"], (
        f"{case_id}: expected {case['rows']} rows, got {len(result.records)}. "
        f"Warnings: {result.warnings}"
    )
    assert all(set(record) == set(COLUMNS) for record in result.records)


def test_unknown_text_falls_back_to_manual_review() -> None:
    result = run_pipeline(
        "A paper about something else entirely.\n\nNo specimen sections here.",
        source_name="unknown.md",
    )
    assert result.adapter_id == "manual"
    assert result.records == []
    assert any("review manual" in warning.casefold() for warning in result.warnings)
