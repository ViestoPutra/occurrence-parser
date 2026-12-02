"""Adapter for Prószyński & Deeleman-Reinhold (2010), Salticidae.

The source Markdown is OCR output, so the parser expects the usual OCR
substitutions: ``Ơ`` for the male sign and ``Q`` for the female sign.  The
adapter keeps those symbols untouched; normalization happens inside the legacy
script.
"""

from __future__ import annotations

from pathlib import Path

from ..adapter import LegacyScriptAdapter, Variant


class ProszynskiAdapter(LegacyScriptAdapter):
    adapter_id = "proszynski"
    display_name = "Prószyński MATERIAL paragraphs (Salticidae)"
    description = (
        "Membaca paragraf 'MATERIAL.' per spesies dan melewati "
        "'COMPARATIVE MATERIAL'. Simbol OCR Ơ/Q dipetakan ke male/female. "
        "Berasal dari pythonOnly/proszynki/parse_proszynski.py."
    )
    script_name = "proszynki/parse_proszynski.py"

    variants: tuple[Variant, ...] = ()
    default_variant = None

    keywords = (
        ("Arthropoda Selecta", 0.35),
        ("COMPARATIVE MATERIAL", 0.30),
        ("Deeleman-Reinhold", 0.15),
        ("Salticidae", 0.10),
        ("MATERIAL.", 0.10),
        ("Leg.", 0.05),
    )

    def _build_args(
        self, source: Path, output_prefix: Path, variant: str | None
    ) -> list[str]:
        return [str(source), str(output_prefix)]
