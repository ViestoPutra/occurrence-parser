"""The end-to-end pipeline: prepare -> detect -> parse -> normalized result."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import marker_to_md
from .adapter import AdapterError, PaperAdapter, ParseResult, brief_error
from .cleaning import clean_markdown
from .config import (
    DETECTION_MARGIN,
    DETECTION_THRESHOLD,
    GENERIC_FALLBACK,
    PDF_BACKEND,
)
from .pdf_to_md import pdf_to_markdown
from .registry import detect_adapters, get_adapter_or_raise
from .schema import normalize_records

PDF_BACKENDS = ("auto", "marker", "pymupdf")


@dataclass
class PreparedSource:
    markdown: str
    warnings: list[str] = field(default_factory=list)
    pages: int | None = None
    backend: str | None = None
    elapsed_seconds: float | None = None


@dataclass
class RunResult:
    source_name: str
    markdown: str
    detection: list[tuple[str, float]]
    adapter_id: str
    adapter_name: str
    variant: str | None
    records: list[dict[str, str]]
    warnings: list[str] = field(default_factory=list)
    stdout: str = ""
    conversion_warnings: list[str] = field(default_factory=list)
    conversion_backend: str | None = None
    conversion_seconds: float | None = None
    llm_used: bool = False
    llm_model: str | None = None

    def score_for(self, adapter_id: str) -> float:
        for item_id, score in self.detection:
            if item_id == adapter_id:
                return score
        return 0.0


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def _convert_pdf(
    filename: str,
    data: bytes,
    pdf_backend: str | None,
    marker_page_range: str | None = None,
) -> PreparedSource:
    """Convert PDF bytes with Marker (preferred) or PyMuPDF (fallback)."""
    backend = (pdf_backend or PDF_BACKEND or "auto").strip().casefold()
    if backend not in PDF_BACKENDS:
        raise ValueError(
            f"Backend PDF tidak dikenal: {pdf_backend!r}. "
            f"Pilih salah satu dari {', '.join(PDF_BACKENDS)}."
        )

    warnings: list[str] = []
    if backend in {"auto", "marker"}:
        if marker_to_md.find_marker_executable() is None:
            if backend == "marker":
                raise marker_to_md.MarkerNotAvailableError(
                    "Backend Marker dipilih, tetapi marker_single tidak "
                    "ditemukan. Pasang marker-pdf atau set "
                    "OCCURRENCE_MARKER_BINARY. Alternatif: pilih PyMuPDF."
                )
            warnings.append(
                "Marker tidak ditemukan; PDF dikonversi dengan PyMuPDF. "
                "Kualitas header/heading dan PDF berfont rusak bisa lebih rendah."
            )
        else:
            try:
                converted = marker_to_md.convert_pdf(
                    data,
                    filename,
                    page_range=marker_page_range,
                )
            except Exception as exc:  # noqa: BLE001 - fall back deliberately
                if backend == "marker":
                    raise
                warnings.append(
                    f"Konversi Marker gagal ({type(exc).__name__}: {exc}); "
                    "memakai PyMuPDF sebagai fallback."
                )
            else:
                return PreparedSource(
                    markdown=converted.markdown,
                    warnings=warnings + list(converted.warnings),
                    pages=converted.pages,
                    backend="marker",
                    elapsed_seconds=converted.elapsed_seconds,
                )

    converted = pdf_to_markdown(data)
    return PreparedSource(
        markdown=converted.markdown,
        warnings=warnings + list(converted.warnings),
        pages=converted.pages,
        backend="pymupdf",
    )


def prepare_markdown(
    filename: str,
    data: bytes,
    *,
    pdf_backend: str | None = None,
    marker_page_range: str | None = None,
) -> PreparedSource:
    """Turn an uploaded PDF/Markdown/TXT file into Markdown text.

    PDF conversion uses Marker by default when it is installed, because it
    recovers layout and repairs broken font mappings.  Set ``pdf_backend`` to
    ``"pymupdf"`` for the fast built-in converter, or ``"marker"`` to require
    Marker.  Markdown uploads are passed through unchanged (apart from
    decoding) so an already-reviewed conversion can be re-parsed
    deterministically.
    """
    suffix = Path(filename).suffix.casefold()
    if suffix == ".pdf":
        return _convert_pdf(filename, data, pdf_backend, marker_page_range)
    if suffix in {".md", ".markdown", ".txt", ".text"}:
        return PreparedSource(markdown=_decode_text(data), backend="markdown")
    raise ValueError(
        f"Format file {suffix or '(tanpa ekstensi)'} tidak didukung. "
        "Gunakan PDF, .md, .markdown, atau .txt."
    )


def run_pipeline(
    markdown: str,
    *,
    source_name: str = "paper.md",
    adapter_id: str | None = None,
    variant: str | None = None,
    use_cleaner: bool = True,
    llm_fallback: bool = False,
    llm_only: bool = False,
    llm_api_key: str | None = None,
    llm_model: str | None = None,
) -> RunResult:
    """Detect (or use) an adapter, parse, and return normalized records.

    ``adapter_id='auto'`` or ``None`` triggers keyword detection.  When no
    adapter reaches the confidence threshold the manual fallback is used
    instead of guessing.

    ``llm_fallback=True`` opts in to one optional Gemini pass, and only when
    the deterministic chain produced zero rows.  ``llm_only=True`` runs Gemini
    first and keeps the deterministic result only as a fallback.  Both are off
    by default and need an API key (argument or ``GEMINI_API_KEY``).
    """
    if use_cleaner:
        markdown = clean_markdown(markdown)

    scored = detect_adapters(markdown)
    detection = [(adapter.adapter_id, score) for adapter, score in scored]

    warnings: list[str] = []
    auto = adapter_id in (None, "", "auto")

    if auto:
        # Ordered fallback chain: every specific adapter above the threshold,
        # then the generic strategy, then manual review.  A specific adapter
        # that matches a keyword but then crashes must not abort the run.
        specific = [
            (item_adapter, score)
            for item_adapter, score in scored
            if item_adapter.adapter_id != "generic"
            and score >= DETECTION_THRESHOLD
        ]
        generic = next(
            (
                item_adapter
                for item_adapter, _score in scored
                if item_adapter.adapter_id == "generic"
            ),
            None,
        )
        manual = get_adapter_or_raise("manual")

        if len(specific) > 1 and specific[0][1] - specific[1][1] < DETECTION_MARGIN:
            warnings.append(
                "Dua adapter memiliki skor berdekatan "
                f"({specific[0][0].adapter_id}={specific[0][1]:.2f}, "
                f"{specific[1][0].adapter_id}={specific[1][1]:.2f}); "
                "periksa hasilnya atau pilih adapter secara manual."
            )
        if not specific:
            warnings.append(
                "Tidak ada adapter spesifik yang melewati ambang deteksi "
                f"({DETECTION_THRESHOLD:.2f})."
            )

        candidates: list[tuple[PaperAdapter, str]] = [
            (item_adapter, "specific") for item_adapter, _ in specific
        ]
        if generic is not None and GENERIC_FALLBACK:
            candidates.append((generic, "generic"))
        candidates.append((manual, "manual"))

        adapter: PaperAdapter | None = None
        parsed: ParseResult | None = None
        for candidate, kind in candidates:
            try:
                candidate_result = candidate.parse(markdown, variant)
            except AdapterError as exc:
                warnings.append(
                    f"{candidate.display_name} gagal: {brief_error(exc)} "
                    "Mencoba strategi berikutnya."
                )
                continue
            except Exception as exc:  # noqa: BLE001 - auto mode must not crash
                warnings.append(
                    f"{candidate.display_name} error tak terduga "
                    f"({type(exc).__name__}: {brief_error(exc)}). "
                    "Mencoba strategi berikutnya."
                )
                continue

            if candidate_result.records or kind == "manual":
                adapter = candidate
                parsed = candidate_result
                break
            warnings.append(
                f"{candidate.display_name} menghasilkan 0 baris; "
                "mencoba strategi berikutnya."
            )

        if adapter is None or parsed is None:
            adapter = manual
            parsed = manual.parse(markdown, None)
            warnings.append("Semua strategi gagal; paper dikirim ke review manual.")
        elif adapter.adapter_id == "manual":
            warnings.append(
                "Tidak ada strategi yang menghasilkan baris; "
                "paper dikirim ke review manual."
            )
    else:
        adapter = get_adapter_or_raise(str(adapter_id))
        if adapter.fallback:
            warnings.append("Adapter fallback dipilih; tidak ada baris yang ditebak.")
        parsed = adapter.parse(markdown, variant)

    records = normalize_records(parsed.records)

    if not records and not any("0 baris" in warning for warning in parsed.warnings):
        parsed.warnings.append("Hasil parse kosong; periksa format dan varian.")

    out_adapter_id = adapter.adapter_id
    out_adapter_name = adapter.display_name
    out_variant = parsed.variant
    llm_used = False
    llm_model_used: str | None = None

    def try_llm():
        """Run the optional Gemini pass; never raise."""
        from .llm.fallback import run_llm_fallback

        try:
            return run_llm_fallback(
                markdown,
                source_name=source_name,
                enabled=True,
                api_key=llm_api_key,
                model=llm_model,
            )
        except Exception as exc:  # noqa: BLE001 - optional layer must not crash
            warnings.append(
                "LLM fallback error tak terduga "
                f"({type(exc).__name__}: {brief_error(exc)}). "
                "Hasil deterministik tetap dipakai."
            )
            return None

    if llm_only:
        llm_result = try_llm()
        if llm_result is not None:
            warnings.extend(llm_result.warnings)
            if llm_result.records:
                records = normalize_records(llm_result.records)
                out_adapter_id = "llm"
                out_adapter_name = "AI parser (Gemini)"
                out_variant = llm_result.model
                llm_used = True
                llm_model_used = llm_result.model
            else:
                warnings.append(
                    "Mode AI tidak menghasilkan baris; hasil deterministik "
                    "dipakai sebagai gantinya."
                )

    # Optional LLM fallback: never replaces a working deterministic result.
    elif llm_fallback and not records:
        llm_result = try_llm()
        if llm_result is not None:
            warnings.extend(llm_result.warnings)
            if llm_result.records:
                records = normalize_records(llm_result.records)
                out_adapter_id = "llm"
                out_adapter_name = "AI parser (Gemini)"
                out_variant = llm_result.model
                llm_used = True
                llm_model_used = llm_result.model

    return RunResult(
        source_name=source_name,
        markdown=markdown,
        detection=detection,
        adapter_id=out_adapter_id,
        adapter_name=out_adapter_name,
        variant=out_variant,
        records=records,
        warnings=warnings + list(parsed.warnings),
        stdout=parsed.stdout,
        llm_used=llm_used,
        llm_model=llm_model_used,
    )


__all__ = [
    "AdapterError",
    "PreparedSource",
    "RunResult",
    "prepare_markdown",
    "run_pipeline",
]
