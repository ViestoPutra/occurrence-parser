"""Adapter for Hulcr & Cognato (2013) and similar taxonomic treatments.

The underlying ``pythonOnly/parse_occurrence.py`` is the most generic of the
three scripts: it handles an existing 29-column Markdown table as well as
"Taxonomic Treatment" sections with ``Examined Material`` blocks.
"""

from __future__ import annotations

from pathlib import Path

from ..adapter import LegacyScriptAdapter, Variant


class HulcrAdapter(LegacyScriptAdapter):
    adapter_id = "hulcr"
    display_name = "Taxonomic treatments (Hulcr & Cognato style)"
    description = (
        "Membaca checklist + bagian 'Taxonomic Treatment' dengan blok "
        "Examined Material/Specimens Examined, atau tabel occurrence yang "
        "sudah memiliki 29 kolom. Berasal dari pythonOnly/parse_occurrence.py."
    )
    script_name = "parse_occurrence.py"

    # One mode.  The legacy script auto-detects table vs. treatment sections.
    variants: tuple[Variant, ...] = ()
    default_variant = None

    keywords = (
        ("Xyleborini of New Guinea", 0.55),
        ("Taxonomic Treatment", 0.15),
        ("Checklist", 0.10),
        ("Examined Material", 0.08),
        ("Specimens Examined", 0.07),
        ("Holotype", 0.05),
    )

    def _build_args(
        self, source: Path, output_prefix: Path, variant: str | None
    ) -> list[str]:
        return [str(source), str(output_prefix)]
