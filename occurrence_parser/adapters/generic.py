"""Generic fallback for taxonomic papers whose headings differ.

The three bundled papers each have a dedicated adapter.  New papers often use
the same *kind* of data (species heading + material/specimen paragraph) with
different labels, for example ``Material.``, ``Material examined:``,
``Specimens studied``, or ``Collection data:``.  Refusing to parse them is
unhelpful when the underlying generic parser (``parse_occurrence.py``) can
already handle most of the structure.

The adapter tries two strategies and keeps whichever finds more rows:

1. normalise common labels to the canonical ``Examined Material.`` /
   ``Type Material.`` vocabulary and delegate to the legacy parser;
2. run the structure-first extractor in :mod:`occurrence_parser.structural`,
   which does not require any particular label.  It segments species
   treatments and finds specimen paragraphs by cue density, so a ``Type:``
   block with no coordinates or date still produces a partial row.

Every generated row is flagged ``generic_adapter`` and ``unverified_format``
so the review UI makes clear that the format was guessed, not recognised with
high confidence.  Rows from strategy 2 also carry ``structural_extraction``.

It deliberately does **not** invent records from arbitrary prose.  A species
heading must be followed by strong specimen evidence; otherwise the adapter
returns zero rows and the pipeline falls back to fully manual review.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..adapter import AdapterError, LegacyScriptAdapter, ParseResult, brief_error
from ..structural import extract_records

#: A generic paper still gets a moderate score so it can be chosen when no
#: dedicated adapter matches.  The pipeline always prefers a dedicated adapter
#: above the detection threshold.
_MAX_SCORE = 0.75

_COORDINATE_RE = re.compile(
    r"\d{1,3}\s*°[^A-Za-z]{0,12}[NS][,\s]+[^A-Za-z]{0,4}\d{1,3}\s*°[^A-Za-z]{0,12}[EW]",
    re.IGNORECASE,
)

#: Any line that starts with a binomial, with or without Markdown decoration.
_BINOMIAL_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?:#{1,6}[ \t]+)?[*_]{0,2}"
    r"[A-Z][a-z]{2,}[ \t]+[a-z][a-z\-]{2,}"
)

#: A label that usually introduces specimen data, including the short
#: ``Type:`` / ``Material:`` forms used by many taxonomic journals.
_SPECIMEN_CUE_RE = re.compile(
    r"(?im)^[ \t]*(?:types?|material|specimens?|collections?|vouchers?|records?)"
    r"\s*[:.\u2014\u2013\-]"
)

#: Order matters: the more specific labels must be normalised first.
_LABEL_NORMALIZERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"^\s*type\s+(?:material|specimens?)"
            r"(?:\s+(?:examined|studied))?\s*[:.\u2014\u2013-]?\s*",
            re.IGNORECASE,
        ),
        "Type Material. ",
    ),
    (
        re.compile(
            r"^\s*(?:non-?type|other|additional)\s+(?:material|specimens?)"
            r"(?:\s+(?:examined|studied))?\s*[:.\u2014\u2013-]?\s*",
            re.IGNORECASE,
        ),
        "Examined Material. ",
    ),
    (
        re.compile(
            r"^\s*(?:material|specimens?)\s+(?:examined|studied)"
            r"\s*[:.\u2014\u2013-]?\s*",
            re.IGNORECASE,
        ),
        "Examined Material. ",
    ),
    (
        re.compile(
            r"^\s*(?:examined|studied)\s+(?:material|specimens?)"
            r"\s*[:.\u2014\u2013-]?\s*",
            re.IGNORECASE,
        ),
        "Examined Material. ",
    ),
    (
        re.compile(
            r"^\s*(?:collection|specimen|species)\s+(?:data|records?)"
            r"\s*[:.\u2014\u2013-]?\s*",
            re.IGNORECASE,
        ),
        "Examined Material. ",
    ),
    (
        re.compile(
            r"^\s*(?:material|specimens?)\s*[:.\u2014\u2013-]\s*",
            re.IGNORECASE,
        ),
        "Examined Material. ",
    ),
    (
        re.compile(r"^\s*records?\s*[:.\u2014\u2013-]\s*", re.IGNORECASE),
        "Examined Material. ",
    ),
)


def normalize_material_labels(markdown: str) -> str:
    """Rewrite common occurrence labels to the legacy parser's vocabulary."""
    lines: list[str] = []
    for line in markdown.splitlines():
        for pattern, replacement in _LABEL_NORMALIZERS:
            updated, count = pattern.subn(replacement, line, count=1)
            if count:
                line = updated
                break
        lines.append(line)
    return "\n".join(lines)


def _has_species_heading(markdown: str) -> bool:
    return bool(
        re.search(
            r"^\s*(?:#{1,6}\s+|\*\*?|__?)[A-Z][a-z]{2,}\s+[a-z][a-z-]{2,}",
            markdown,
            re.MULTILINE,
        )
    )


def _add_flags(records: list[dict[str, str]], flags: tuple[str, ...]) -> None:
    for record in records:
        existing = [
            item.strip() for item in record.get("qc_flags", "").split(";") if item.strip()
        ]
        merged = sorted(set(existing) | set(flags))
        record["qc_flags"] = "; ".join(merged)


class GenericAdapter(LegacyScriptAdapter):
    adapter_id = "generic"
    display_name = "Generic taxonomic fallback (eksperimental)"
    description = (
        "Dua strategi: menormalkan label umum ('Material examined', 'Type:', "
        "'Specimens studied') untuk parser legacy, lalu ekstraksi struktural "
        "yang mencari heading binomial + blok spesimen tanpa label khusus. "
        "Semua baris diberi flag 'generic_adapter' dan 'unverified_format'."
    )
    script_name = "parse_occurrence.py"

    variants = ()
    default_variant = None

    # Detection is intentionally structural as well as keyword-based.  A paper
    # may use different labels but still have binomial headings and specimen
    # cues.
    keywords = (
        ("Material examined", 0.12),
        ("Specimens examined", 0.12),
        ("Examined material", 0.10),
        ("Material studied", 0.08),
        ("Collection data", 0.08),
        ("Taxonomic Treatment", 0.08),
        ("Type material", 0.05),
        ("Holotype", 0.04),
        ("Paratype", 0.04),
        ("leg.", 0.03),
    )

    def _build_args(
        self, source: Path, output_prefix: Path, variant: str | None
    ) -> list[str]:
        return [str(source), str(output_prefix)]

    def detect(self, markdown: str) -> float:
        score = super().detect(markdown)
        if _has_species_heading(markdown) or _BINOMIAL_HEADING_RE.search(markdown):
            score += 0.10
        if _SPECIMEN_CUE_RE.search(markdown):
            score += 0.06
        if re.search(r"\b(?:leg\.|coll\.|collector)\b", markdown, re.IGNORECASE):
            score += 0.04
        if _COORDINATE_RE.search(markdown):
            score += 0.04
        if re.search(
            r"\b(?:holotype|paratype|syntype|lectotype|neotype)\b",
            markdown,
            re.IGNORECASE,
        ):
            score += 0.04
        return round(min(score, _MAX_SCORE), 3)

    def parse(self, markdown: str, variant: str | None = None) -> ParseResult:
        normalized = normalize_material_labels(markdown)
        warnings: list[str] = []
        legacy_records: list[dict[str, str]] = []
        legacy_variant: str | None = None
        legacy_stdout = ""

        try:
            legacy = super().parse(normalized, variant)
        except AdapterError as exc:
            warnings.append(
                "Parser label legacy tidak menemukan format yang didukung "
                f"({brief_error(exc)}). Beralih ke ekstraksi struktural."
            )
        else:
            legacy_records = legacy.records
            legacy_variant = legacy.variant
            legacy_stdout = legacy.stdout
            warnings.extend(legacy.warnings)

        structural_records, structural_warnings = extract_records(markdown)
        warnings.extend(structural_warnings)

        # Legacy rows win when both strategies find the same species: they are
        # usually richer and have been regression-tested.  Structural rows add
        # species that the label-based parser could not see at all.
        legacy_names = {
            record.get("scientificName", "").casefold()
            for record in legacy_records
            if record.get("scientificName")
        }
        structural_only = [
            record
            for record in structural_records
            if record.get("scientificName", "").casefold() not in legacy_names
        ]

        _add_flags(legacy_records, ("generic_adapter", "unverified_format"))
        _add_flags(
            structural_only,
            ("generic_adapter", "unverified_format", "structural_extraction"),
        )

        records = list(legacy_records) + structural_only

        if structural_only:
            warnings.append(
                f"Ekstraksi struktural menambahkan {len(structural_only)} baris "
                "dari heading binomial + blok spesimen."
            )
        if normalized != markdown and legacy_records:
            warnings.append(
                "Label material dinormalisasi ke format parser umum "
                "('Examined Material'/'Type Material')."
            )
        if records:
            warnings.append(
                f"Adapter generik menghasilkan {len(records)} kandidat. "
                "Format paper tidak dikenali dengan yakin; periksa semua baris "
                "ber-flag sebelum ekspor."
            )

        return ParseResult(
            records=records,
            adapter_id=self.adapter_id,
            variant=legacy_variant,
            warnings=warnings,
            stdout=legacy_stdout,
        )


__all__ = ["GenericAdapter", "normalize_material_labels"]
