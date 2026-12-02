"""Fallback when no known format is detected.

It intentionally extracts nothing.  Guessing generic records without an
adapter is worse than sending the paper to manual review, and the UI makes the
empty result obvious.
"""

from __future__ import annotations

from ..adapter import PaperAdapter, ParseResult


class ManualAdapter(PaperAdapter):
    adapter_id = "manual"
    display_name = "Manual / format belum dikenal"
    description = (
        "Tidak ada adapter yang cocok. Tidak ada baris yang ditebak; review "
        "manual diperlukan, atau tambahkan adapter baru untuk format ini."
    )
    fallback = True

    def parse(self, markdown: str, variant: str | None = None) -> ParseResult:
        return ParseResult(
            records=[],
            adapter_id=self.adapter_id,
            variant=None,
            warnings=[
                "Format tidak dikenali dan tidak ada adapter yang dipilih. "
                "Pilih adapter secara manual di sidebar atau tambahkan adapter baru."
            ],
        )
