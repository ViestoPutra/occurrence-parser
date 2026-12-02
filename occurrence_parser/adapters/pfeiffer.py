"""Adapter for Pfeiffer et al. (2011), The Formicidae of Borneo.

``parse_pfeiffer.py`` exposes two modes:

* ``records``  -> "Collection data:" blocks (specimen records, pp. 15-16);
* ``appendix`` -> Appendix 1 checklist (pp. 32-58).

The appendix mode is the default because the bundled full-paper Markdown has
the appendix but not the ``## `` specimen headings required by ``records``.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..adapter import AdapterError, LegacyScriptAdapter, Variant


class PfeifferAdapter(LegacyScriptAdapter):
    adapter_id = "pfeiffer"
    display_name = "Pfeiffer 2011 checklist (Formicidae of Borneo)"
    description = (
        "Mode 'appendix' membaca Appendix 1 (daftar spesies/subspesies); "
        "mode 'records' membaca blok 'Collection data:' yang dipisahkan "
        "heading '## '. Berasal dari pythonOnly/pfeiffer/parse_pfeiffer.py."
    )
    script_name = "pfeiffer/parse_pfeiffer.py"

    variants = (
        Variant(
            "appendix",
            "Appendix 1 (checklist)",
            "Daftar nama, authorship, kode tipe, dan referensi.",
        ),
        Variant(
            "records",
            "Specimen records (Collection data)",
            "Membutuhkan Markdown dengan heading '## ' per takson.",
        ),
    )
    default_variant = "appendix"

    keywords = (
        ("The Formicidae of Borneo", 0.50),
        ("Appendix 1. List of species", 0.20),
        ("Collection data:", 0.12),
        ("Species and subspecies Type", 0.10),
        ("Asian Myrmecology", 0.08),
    )

    def pick_variant(self, markdown: str) -> str:
        if "Appendix 1. List of species" in markdown:
            return "appendix"
        if "Species and subspecies Type" in markdown:
            return "appendix"
        if re.search(r"^## .+$", markdown, re.MULTILINE) and "Collection data:" in markdown:
            return "records"
        if "Collection data:" in markdown:
            return "records"
        return self.default_variant or "appendix"

    def validate_input(self, markdown: str, variant: str | None) -> None:
        if variant == "appendix":
            if "Species and subspecies Type" not in markdown:
                raise AdapterError(
                    "Mode 'appendix' membutuhkan header 'Species and subspecies "
                    "Type ...'. Markdown ini tidak memilikinya; jika berasal "
                    "dari PDF, konversi tabel mungkin belum sempurna. Gunakan "
                    "Markdown hasil konversi yang sudah diperiksa, atau pilih "
                    "mode/adaptor lain."
                )
            return
        if variant != "records":
            return
        if not re.search(r"^## .+$", markdown, re.MULTILINE):
            raise AdapterError(
                "Mode 'records' membutuhkan heading Markdown '## ' per takson. "
                "Untuk paper lengkap, pilih mode 'appendix', atau konversi "
                "halaman specimen records secara terpisah."
            )
        if "Collection data:" not in markdown:
            raise AdapterError(
                "Mode 'records' tidak menemukan teks 'Collection data:'."
            )

    def _build_args(
        self, source: Path, output_prefix: Path, variant: str | None
    ) -> list[str]:
        return [variant or "appendix", str(source), str(output_prefix)]
