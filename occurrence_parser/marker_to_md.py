"""PDF -> Markdown conversion through an external Marker installation.

Marker (``marker-pdf``) gives much better layout, heading, and table recovery
than the built-in PyMuPDF converter, especially for PDFs whose fonts map to
garbage.  It is intentionally kept in a separate virtual environment because
its dependencies (torch, surya, ...) are heavy and conflict with the web app.

The converter is a subprocess wrapper, so the application stays pure Python
and a Marker crash cannot take down the UI.  Unlike the reference
``pdf_converter.py`` this wrapper:

* treats a non-zero Marker exit code as success when a Markdown file was
  written (Marker exits ``1`` on Windows after failing to stop its
  ``llama-server`` child even though conversion succeeded);
* locates the output at ``<output_dir>/<stem>/<stem>.md`` (Marker 2.x) as
  well as ``<output_dir>/<stem>.md`` (older versions);
* kills only the ``llama-server`` processes spawned during the run, leaving
  any server the user already had running untouched.
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config


class MarkerNotAvailableError(RuntimeError):
    """Raised when Marker is selected but cannot be found."""


class MarkerConversionError(RuntimeError):
    """Raised when Marker produced no usable Markdown."""


@dataclass
class MarkerConversionResult:
    markdown: str
    pages: int | None
    warnings: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_file() else None


def find_marker_executable() -> Path | None:
    """Find ``marker_single`` on PATH, via env, or in a known venv."""
    configured = _env_path("OCCURRENCE_MARKER_BINARY")
    if configured is not None:
        return configured

    on_path = shutil.which("marker_single")
    if on_path:
        return Path(on_path)

    candidates: list[Path] = [
        config.PROJECT_ROOT / ".venv-marker" / "Scripts" / "marker_single.exe",
        config.PROJECT_ROOT / ".venv-marker" / "bin" / "marker_single",
        config.PROJECT_ROOT.parent
        / ".venv-marker"
        / "Scripts"
        / "marker_single.exe",
        config.PROJECT_ROOT.parent / ".venv-marker" / "bin" / "marker_single",
    ]
    # Marker is often installed in a sibling project (the original converter).
    try:
        siblings = sorted(config.PROJECT_ROOT.parent.glob("*/.venv-marker"))
    except OSError:
        siblings = []
    for venv in siblings:
        candidates.append(venv / "Scripts" / "marker_single.exe")
        candidates.append(venv / "bin" / "marker_single")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_llama_server() -> Path | None:
    """Find the llama.cpp server binary used by Surya's local backend."""
    configured = _env_path("LLAMA_CPP_BINARY")
    if configured is not None:
        return configured

    on_path = shutil.which("llama-server")
    if on_path:
        return Path(on_path)

    local = config.PROJECT_ROOT / ".tools" / "llama.cpp" / "llama-server.exe"
    if local.is_file():
        return local

    tools_dir = config.PROJECT_ROOT / ".tools"
    if tools_dir.is_dir():
        try:
            for candidate in tools_dir.rglob("llama-server.exe"):
                return candidate
        except OSError:
            pass
    return None


def is_available() -> bool:
    return find_marker_executable() is not None


def _safe_stem(stem: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")
    return cleaned[:80] or "input"


def _count_pages(data: bytes) -> int | None:
    try:
        import pymupdf  # type: ignore[import-not-found]
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore[import-not-found]
        except ImportError:
            return None
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        return None
    try:
        return document.page_count
    finally:
        document.close()


def _find_markdown(output_dir: Path, stem: str) -> Path | None:
    """Return the newest Markdown file Marker wrote for ``stem``."""
    direct = [
        output_dir / f"{stem}.md",
        output_dir / stem / f"{stem}.md",
    ]
    for candidate in direct:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate

    try:
        markdown_files = sorted(
            output_dir.rglob("*.md"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return None
    if not markdown_files:
        return None
    preferred = [path for path in markdown_files if path.stem == stem]
    return (preferred or markdown_files)[0]


# ------------------------------------------------------------------ cleanup
def _snapshot_llama_pids() -> set[int]:
    if os.name == "nt":
        try:
            result = subprocess.run(
                [
                    "tasklist",
                    "/FI",
                    "IMAGENAME eq llama-server.exe",
                    "/FO",
                    "CSV",
                    "/NH",
                ],
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
        except OSError:
            return set()
        pids: set[int] = set()
        for row in csv.reader(result.stdout.splitlines()):
            if row and row[0].strip().isdigit():
                pids.add(int(row[0]))
        return pids

    try:
        result = subprocess.run(
            ["pgrep", "-f", r"llama-server"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return set()
    return {int(line) for line in result.stdout.split() if line.isdigit()}


def _snapshot_helper_pids(marker: Path) -> set[int]:
    """Snapshot Marker-related processes before a conversion.

    Marker leaves both ``llama-server`` and Python workers alive on Windows.
    Only processes that appear after the snapshot are killed later, so a
    pre-existing server is never touched.
    """
    if os.name != "nt":
        pids = _snapshot_llama_pids()
        venv_root = str(marker.parent.parent)
        try:
            result = subprocess.run(
                ["pgrep", "-f", venv_root],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            return pids
        pids |= {int(line) for line in result.stdout.split() if line.isdigit()}
        return pids

    venv_root = str(marker.parent.parent).replace("'", "''")
    script = (
        f"$root = '{venv_root}'; "
        "Get-CimInstance Win32_Process | "
        "Where-Object { "
        "($_.ExecutablePath -and "
        "$_.ExecutablePath.ToLower().StartsWith($root.ToLower())) "
        "-or $_.Name -eq 'llama-server.exe' "
        "} | ForEach-Object { $_.ProcessId }"
    )
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return _snapshot_llama_pids()
    if result.returncode != 0:
        return _snapshot_llama_pids()
    pids = {
        int(line) for line in result.stdout.splitlines() if line.strip().isdigit()
    }
    return pids | _snapshot_llama_pids()


def _kill_pids(pids: set[int]) -> None:
    for pid in pids:
        if pid == os.getpid():
            continue
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                capture_output=True,
                check=False,
            )
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _kill_new_helper_processes(before: set[int], marker: Path) -> list[int]:
    after = _snapshot_helper_pids(marker)
    new_pids = after - before
    if new_pids:
        _kill_pids(new_pids)
    return sorted(new_pids)


def _failure_details(stdout: str, stderr: str, limit: int = 1500) -> str:
    details = (stderr.strip() or stdout.strip()).strip()
    if not details:
        return "Marker tidak memberi pesan kesalahan."
    details = re.sub(r"\s+", " ", details)
    return details[-limit:]


def _hint_for_failure(details: str) -> str | None:
    lowered = details.casefold()
    if "docker binary not found" in lowered or "vllm" in lowered:
        return (
            "Marker memilih backend vLLM tetapi Docker tidak tersedia. "
            "Hapus SURYA_INFERENCE_BACKEND=vllm agar backend llama.cpp dipakai."
        )
    if "llama-server" in lowered:
        return (
            "llama-server tidak ditemukan. Set LLAMA_CPP_BINARY ke binary "
            "llama.cpp, atau letakkan di .tools/llama.cpp/llama-server.exe."
        )
    if "out of memory" in lowered or "cuda" in lowered:
        return (
            "Memori GPU/CPU tidak cukup. Set OCCURRENCE_MARKER_MODE=fast dan "
            "tutup aplikasi lain, atau gunakan backend PyMuPDF."
        )
    return None


def convert_pdf(
    data: bytes,
    filename: str,
    *,
    page_range: str | None = None,
    timeout: int | None = None,
) -> MarkerConversionResult:
    """Run Marker on PDF ``data`` and return the generated Markdown.

    ``page_range`` follows Marker's syntax (for example ``"0-2"``); it is
    mainly useful for spot checks because CPU conversion is slow.
    """
    marker = find_marker_executable()
    if marker is None:
        raise MarkerNotAvailableError(
            "Marker belum ditemukan. Pasang marker-pdf di environment terpisah "
            "atau set OCCURRENCE_MARKER_BINARY ke marker_single. "
            "Alternatif cepat: pilih backend PyMuPDF."
        )

    environment = os.environ.copy()
    if os.name == "nt":
        environment.setdefault("SURYA_INFERENCE_BACKEND", "llamacpp")
    llama_server = find_llama_server()
    if llama_server is not None:
        environment.setdefault("LLAMA_CPP_BINARY", str(llama_server))

    stem = _safe_stem(Path(filename).stem)
    requested_range = (
        page_range if page_range is not None else config.MARKER_PAGE_RANGE
    )
    limit = timeout if timeout is not None else config.MARKER_TIMEOUT_SECONDS

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="occurrence_marker_") as temporary_dir:
        temporary_path = Path(temporary_dir)
        source_path = temporary_path / f"{stem}.pdf"
        source_path.write_bytes(data)

        command = [
            str(marker),
            str(source_path),
            "--output_format",
            "markdown",
            "--output_dir",
            temporary_dir,
            "--mode",
            config.MARKER_MODE,
            "--force_ocr",
            "--disable_image_extraction",
        ]
        if requested_range:
            command.extend(["--page_range", requested_range])

        before_pids = _snapshot_helper_pids(marker)
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                check=False,
                encoding="utf-8",
                errors="replace",
                env=environment,
                timeout=limit,
            )
        except subprocess.TimeoutExpired as exc:
            raise MarkerConversionError(
                f"Marker timeout setelah {limit} detik. "
                "Naikkan OCCURRENCE_MARKER_TIMEOUT atau pilih backend PyMuPDF."
            ) from exc
        finally:
            killed = _kill_new_helper_processes(before_pids, marker)

        markdown_path = _find_markdown(temporary_path, stem)
        warnings: list[str] = []
        if markdown_path is None:
            details = _failure_details(completed.stdout, completed.stderr)
            hint = _hint_for_failure(details)
            message = (
                f"Marker keluar dengan kode {completed.returncode} tanpa "
                f"menghasilkan Markdown untuk {filename}."
            )
            if hint:
                message = f"{message} {hint}"
            raise MarkerConversionError(f"{message} {details}".strip())

        markdown = markdown_path.read_text(encoding="utf-8", errors="replace")
        if not markdown.strip():
            raise MarkerConversionError(
                f"Marker menghasilkan Markdown kosong untuk {filename}."
            )

        if completed.returncode != 0:
            warnings.append(
                f"Marker keluar dengan kode {completed.returncode}, tetapi "
                "Markdown berhasil dibuat. Ini normal di Windows ketika proses "
                "llama-server tidak bisa dihentikan oleh Marker; proses baru "
                "sudah dibersihkan aplikasi."
            )
        if killed:
            warnings.append(
                f"{len(killed)} proses sisa Marker (llama-server/python) "
                "dihentikan."
            )
        if len(markdown.strip()) < 100:
            warnings.append(
                "Marker menghasilkan teks sangat sedikit; PDF mungkin bukan "
                "dokumen teks dan perlu diperiksa manual."
            )

        return MarkerConversionResult(
            markdown=markdown,
            pages=_count_pages(data),
            warnings=warnings,
            elapsed_seconds=time.monotonic() - started,
        )


__all__ = [
    "MarkerConversionError",
    "MarkerConversionResult",
    "MarkerNotAvailableError",
    "convert_pdf",
    "find_llama_server",
    "find_marker_executable",
    "is_available",
]
