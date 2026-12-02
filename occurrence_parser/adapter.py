"""Adapter interface and the shared legacy-script runner.

An adapter is deliberately small: it knows how to recognise one paper layout
and how to turn Markdown into normalized occurrence records.  The three first
adapters are thin wrappers around scripts that already live in ``pythonOnly/``;
those files are never edited or imported (so their ``sys.argv`` code cannot run
at import time).

Adding a new format means adding one subclass and registering it.  A new
adapter can use the legacy runner, or implement ``parse`` from scratch.
"""

from __future__ import annotations

import csv
import os
import re
import subprocess
import sys
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from .config import LEGACY_DIR, PARSE_TIMEOUT_SECONDS
from .schema import COLUMNS, normalize_record


class AdapterError(RuntimeError):
    """Raised when an adapter cannot parse its input."""


def brief_error(exc: Exception, limit: int = 280) -> str:
    """Return a one-paragraph, path-free summary of an adapter failure.

    Legacy parser errors contain a full traceback and a temporary path.  The
    UI only needs the first line and the final exception message.
    """
    raw = str(exc)
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if "Traceback (most recent call last):" in raw and lines:
        head = lines[0]
        tail = next(
            (
                line
                for line in reversed(lines)
                if re.match(
                    r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning)?:",
                    line,
                )
            ),
            "",
        )
        if tail:
            tail = re.split(r"\s+in\s+[A-Za-z]:\\", tail)[0]
            text = f"{head} {tail}"
        else:
            text = head
    else:
        text = " ".join(raw.split())

    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "\u2026"


@dataclass(frozen=True)
class Variant:
    """A parser mode that the user may need to choose explicitly.

    Pfeiffer is the current example: the same Markdown can be parsed as the
    specimen-record section (``records``) or as Appendix 1 (``appendix``).
    """

    id: str
    label: str
    description: str = ""


@dataclass
class ParseResult:
    """What every adapter returns to the pipeline."""

    records: list[dict[str, str]]
    adapter_id: str
    variant: str | None = None
    warnings: list[str] = field(default_factory=list)
    stdout: str = ""


class PaperAdapter(ABC):
    """Contract implemented by every format adapter.

    Attributes
    ----------
    adapter_id:
        Stable identifier used in the UI, tests and session state.
    display_name / description:
        Human-readable labels shown in the web UI.
    variants / default_variant:
        Optional parser modes.  Adapters with one mode leave ``variants`` empty.
    fallback:
        ``True`` only for the manual fallback; fallbacks are excluded from
        automatic detection.
    """

    adapter_id: str = ""
    display_name: str = ""
    description: str = ""
    variants: tuple[Variant, ...] = ()
    default_variant: str | None = None
    fallback: bool = False

    def detect(self, markdown: str) -> float:
        """Return a confidence score in ``[0, 1]`` for this layout."""
        return 0.0

    def pick_variant(self, markdown: str) -> str | None:
        """Choose a variant when the caller did not specify one."""
        return self.default_variant

    def variant_label(self, variant_id: str | None) -> str:
        if not variant_id:
            return "default"
        for variant in self.variants:
            if variant.id == variant_id:
                return variant.label
        return variant_id

    @abstractmethod
    def parse(self, markdown: str, variant: str | None = None) -> ParseResult:
        """Parse Markdown into normalized records."""


class KeywordAdapter(PaperAdapter):
    """Detection based on distinctive phrases found in the paper text.

    Scores are additive and capped at 1.0.  Keep the weights of generic words
    (``holotype``, ``material``) low so a distinctive title dominates.
    """

    keywords: tuple[tuple[str, float], ...] = ()

    def detect(self, markdown: str) -> float:
        haystack = markdown.casefold()
        score = 0.0
        for keyword, weight in self.keywords:
            if keyword.casefold() in haystack:
                score += weight
        return round(min(score, 1.0), 3)


class LegacyScriptAdapter(KeywordAdapter):
    """Run one of the original scripts in a temporary folder and read its CSV.

    The scripts are invoked as subprocesses on purpose:

    * ``pythonOnly/parse_occurrence.py`` reads ``sys.argv`` at import time;
    * the scripts write files next to the output prefix;
    * a crashing parser cannot take the web server process down with it.

    Each subclass only declares its script and argument order.
    """

    script_name: str = ""

    def __init__(self) -> None:
        self.script_path = (LEGACY_DIR / self.script_name).resolve()

    # ------------------------------------------------------------------ hooks
    def _build_args(
        self, source: Path, output_prefix: Path, variant: str | None
    ) -> list[str]:
        """Return the arguments after the script path."""
        raise NotImplementedError

    def validate_input(self, markdown: str, variant: str | None) -> None:
        """Optional cheap guard before starting a subprocess."""

    # ------------------------------------------------------------------ runner
    def parse(self, markdown: str, variant: str | None = None) -> ParseResult:
        if not self.script_path.exists():
            raise AdapterError(
                f"Skrip legacy tidak ditemukan: {self.script_path}. "
                "Set OCCURRENCE_LEGACY_DIR ke folder pythonOnly."
            )

        if variant is None:
            variant = self.pick_variant(markdown)

        if self.variants:
            valid = {item.id for item in self.variants}
            if variant not in valid:
                raise AdapterError(
                    f"Variant {variant!r} tidak dikenal untuk {self.adapter_id}; "
                    f"pilih salah satu: {sorted(valid)}"
                )

        self.validate_input(markdown, variant)

        with tempfile.TemporaryDirectory(prefix=f"occ_{self.adapter_id}_") as tmp:
            workdir = Path(tmp)
            source = workdir / "paper.md"
            output_prefix = workdir / "occurrences"
            source.write_text(markdown, encoding="utf-8")

            command = [
                sys.executable,
                str(self.script_path),
                *self._build_args(source, output_prefix, variant),
            ]
            env = {
                **os.environ,
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
            }

            try:
                completed = subprocess.run(
                    command,
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=PARSE_TIMEOUT_SECONDS,
                    env=env,
                )
            except subprocess.TimeoutExpired as exc:
                raise AdapterError(
                    f"{self.display_name} melebihi batas "
                    f"{PARSE_TIMEOUT_SECONDS} detik."
                ) from exc

            stdout = (completed.stdout or "").strip()
            stderr = (completed.stderr or "").strip()

            if completed.returncode != 0:
                detail = stderr or stdout or "tanpa pesan"
                raise AdapterError(
                    f"{self.display_name} gagal (exit {completed.returncode}).\n{detail}"
                )

            csv_path = output_prefix.with_suffix(".csv")
            if not csv_path.exists():
                raise AdapterError(
                    f"{self.display_name} selesai tetapi tidak menulis CSV. "
                    f"Output: {stdout or '(kosong)'}"
                )

            records = self._read_csv(csv_path)

        warnings: list[str] = []
        if not records:
            warnings.append(
                f"{self.display_name} menghasilkan 0 baris. Periksa apakah "
                "varian/format paper sudah sesuai."
            )
        if stderr:
            warnings.append(f"stderr: {stderr}")
        warnings.extend(self._warnings_from_stdout(stdout))

        return ParseResult(
            records=records,
            adapter_id=self.adapter_id,
            variant=variant,
            warnings=warnings,
            stdout=stdout,
        )

    @staticmethod
    def _read_csv(path: Path) -> list[dict[str, str]]:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise AdapterError(f"CSV tanpa header: {path.name}")
            return [normalize_record(row) for row in reader]

    @staticmethod
    def _warnings_from_stdout(stdout: str) -> list[str]:
        warnings: list[str] = []
        for line in stdout.splitlines():
            lowered = line.casefold()
            if lowered.startswith("unparsed entries:") and not lowered.endswith(" 0"):
                warnings.append(line.strip())
            if (
                lowered.startswith("checklist species without heading:")
                and "[]" not in line
            ):
                warnings.append(line.strip())
        return warnings

    # ------------------------------------------------------------------ misc
    def script_relative_path(self) -> str:
        return self.script_name


# Re-exported for type checkers / callers that only need the column list.
__all__ = [
    "AdapterError",
    "COLUMNS",
    "brief_error",
    "KeywordAdapter",
    "LegacyScriptAdapter",
    "PaperAdapter",
    "ParseResult",
    "Variant",
]
