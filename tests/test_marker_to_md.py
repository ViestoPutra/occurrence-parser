"""Tests for the Marker subprocess wrapper (no Marker installation needed)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from occurrence_parser import marker_to_md, pipeline
from occurrence_parser.pdf_to_md import ConversionResult


def test_find_markdown_prefers_nested_marker_2_output(tmp_path: Path) -> None:
    nested = tmp_path / "paper" / "paper.md"
    nested.parent.mkdir()
    nested.write_text("# nested", encoding="utf-8")

    found = marker_to_md._find_markdown(tmp_path, "paper")

    assert found == nested


def test_find_markdown_accepts_flat_legacy_output(tmp_path: Path) -> None:
    flat = tmp_path / "paper.md"
    flat.write_text("# flat", encoding="utf-8")

    assert marker_to_md._find_markdown(tmp_path, "paper") == flat


def test_convert_accepts_output_when_marker_exits_nonzero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[list[str]] = []

    def fake_run(command, **_kwargs):
        commands.append(list(command))
        output_dir = Path(command[command.index("--output_dir") + 1])
        source = Path(command[1])
        target = output_dir / source.stem / f"{source.stem}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# Paper\n\nConverted body.\n", encoding="utf-8")
        return subprocess.CompletedProcess(
            command,
            returncode=1,
            stdout="",
            stderr="Failed to stop llamacpp (pid 1): [WinError 87]",
        )

    monkeypatch.setattr(
        marker_to_md, "find_marker_executable", lambda: tmp_path / "marker_single.exe"
    )
    monkeypatch.setattr(marker_to_md, "find_llama_server", lambda: None)
    monkeypatch.setattr(marker_to_md, "_snapshot_helper_pids", lambda marker: set())
    monkeypatch.setattr(
        marker_to_md, "_kill_new_helper_processes", lambda before, marker: []
    )
    monkeypatch.setattr(marker_to_md.subprocess, "run", fake_run)

    result = marker_to_md.convert_pdf(b"%PDF-1.4 fake", "paper.pdf")

    assert result.markdown.startswith("# Paper")
    assert result.pages is None  # the fake bytes are not a real PDF
    assert any("kode 1" in warning for warning in result.warnings)
    assert commands and "--force_ocr" in commands[0]
    assert "--disable_image_extraction" in commands[0]


def test_convert_reports_missing_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(marker_to_md, "find_marker_executable", lambda: None)

    with pytest.raises(marker_to_md.MarkerNotAvailableError):
        marker_to_md.convert_pdf(b"%PDF-1.4 fake", "paper.pdf")


def test_auto_backend_falls_back_to_pymupdf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pipeline.marker_to_md, "find_marker_executable", lambda: Path("marker_single")
    )

    def fail_marker(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline.marker_to_md, "convert_pdf", fail_marker)
    monkeypatch.setattr(
        pipeline,
        "pdf_to_markdown",
        lambda _data: ConversionResult(
            markdown="fallback text", pages=1, warnings=["pymupdf warning"]
        ),
    )

    prepared = pipeline.prepare_markdown("paper.pdf", b"fake", pdf_backend="auto")

    assert prepared.backend == "pymupdf"
    assert prepared.markdown == "fallback text"
    assert "pymupdf warning" in prepared.warnings
    assert any("Marker gagal" in warning for warning in prepared.warnings)


def test_explicit_marker_backend_does_not_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        pipeline.marker_to_md, "find_marker_executable", lambda: Path("marker_single")
    )

    def fail_marker(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline.marker_to_md, "convert_pdf", fail_marker)

    with pytest.raises(RuntimeError, match="boom"):
        pipeline.prepare_markdown("paper.pdf", b"fake", pdf_backend="marker")


def test_marker_page_range_is_forwarded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        pipeline.marker_to_md, "find_marker_executable", lambda: Path("marker_single")
    )
    captured: dict[str, object] = {}

    def fake_convert(data, filename, **kwargs):
        captured.update(data=data, filename=filename, **kwargs)
        return marker_to_md.MarkerConversionResult(
            markdown="# Paper", pages=3, elapsed_seconds=1.0
        )

    monkeypatch.setattr(pipeline.marker_to_md, "convert_pdf", fake_convert)

    prepared = pipeline.prepare_markdown(
        "paper.pdf",
        b"fake",
        pdf_backend="marker",
        marker_page_range="0-2",
    )

    assert prepared.backend == "marker"
    assert prepared.pages == 3
    assert captured["page_range"] == "0-2"


def test_unknown_pdf_backend_is_rejected() -> None:
    with pytest.raises(ValueError, match="Backend PDF tidak dikenal"):
        pipeline.prepare_markdown("paper.pdf", b"fake", pdf_backend="magic")
