"""Optional PDF-path regression test (skipped when PyMuPDF is absent)."""

from __future__ import annotations

import pytest

from occurrence_parser.config import PROJECT_ROOT
from occurrence_parser.pipeline import prepare_markdown, run_pipeline

pytest.importorskip("pymupdf")

PDF = (
    PROJECT_ROOT
    / "data"
    / "Pfeiffer 2011 The Formicidae of Borneo (Insecta Hymenoptera).pdf"
)


@pytest.mark.skipif(not PDF.exists(), reason="sample PDF not present")
def test_pfeiffer_pdf_reaches_same_row_count_as_reviewed_markdown() -> None:
    prepared = prepare_markdown(
        PDF.name,
        PDF.read_bytes(),
        pdf_backend="pymupdf",
    )
    assert prepared.pages == 50

    result = run_pipeline(
        prepared.markdown,
        source_name=PDF.name,
        adapter_id="pfeiffer",
        variant="appendix",
    )
    assert len(result.records) == 779, result.warnings
