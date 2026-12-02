"""Structure-first extraction for taxonomic papers with unfamiliar layouts.

The paper-specific adapters and the legacy scripts expect a particular set of
labels (``Examined Material``, ``MATERIAL.``, ...).  Unseen papers often use
other labels (``Type:``, ``Material:``, ``Specimens:``) or no label at all.

This module does not try to recognise the *paper*.  It looks for the *records*:

1. segment the text into species treatments (a binomial heading followed by
   the description of that species);
2. inside each treatment find the paragraph that looks like specimen data, by
   counting specimen cues (label, coordinates, date, collector, institution,
   collector number, count) instead of requiring one exact label;
3. extract each field independently, so a missing coordinate or date never
   removes the whole row.

Everything here is deliberately conservative.  A block must contain a species
heading *and* strong specimen evidence, and every produced row is flagged for
manual review by the adapter that calls this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schema import COLUMNS, empty_record

# --------------------------------------------------------------------- heading

_MARKDOWN_PREFIX_RE = re.compile(
    r"^[ \t]{0,3}(?:#{1,6}[ \t]+|>[ \t]*|[-*+][ \t]+)?"
)
_ITALIC_WRAP_RE = re.compile(r"^[*_]{1,3}(?P<body>.*?)[*_]{1,3}$")

_BINOMIAL_RE = re.compile(
    r"^(?P<genus>[A-Z][a-z]{2,})\s+"
    r"(?P<species>[a-z][a-z\-]{2,})"
    r"(?:\s+(?P<infra_rank>subsp\.|var\.|f\.)\s+(?P<infra_name>[a-z][a-z\-]+))?"
    r"(?P<rest>.*)$"
)

#: Capitalised words that look like a genus but start an ordinary sentence or
#: a morphological description.  Keeping this list broad is what stops prose
#: from being mistaken for a species heading.
_GENUS_STOPLIST = frozenset(
    {
        "a", "about", "above", "academic", "according", "across", "additionally",
        "after", "again", "against", "all", "also", "although", "among",
        "amongst", "an", "and", "another", "anther", "any", "appendix", "are",
        "around", "as",
        "at", "based", "because", "before", "below", "between", "biology",
        "bract", "bracts", "both", "but", "by", "calyx", "center", "column", "comments",
        "conclusion", "conservation", "corolla", "data", "description",
        "detailed", "diagnosis", "discussion", "distribution", "dorsal",
        "during", "each", "ecology", "either", "epiphyte", "etymology",
        "examination", "figure", "figures", "fig", "finally", "floral",
        "flower", "flowers", "for", "from", "furthermore", "genus", "habitat",
        "hence", "here", "however", "if", "in", "inflorescence", "introduction",
        "it", "its", "key", "labellum", "lateral", "later", "leaves", "lip",
        "living", "many", "material", "materials", "measurements", "methods",
        "moreover", "morphological", "most", "new", "nevertheless", "no",
        "none", "not", "notes", "of", "on", "only", "or", "other", "our",
        "ovary", "overall", "pedicel", "petal", "petals", "phenology",
        "photographs", "plate", "pollinia", "previously", "recent",
        "references", "remarks", "result", "results", "root", "roots",
        "sampling", "sepal", "sepals", "several", "similar", "since", "some",
        "species", "specimen", "specimens", "stem", "subsequently", "such",
        "supplementary", "systematics", "table", "tables", "taxonomic",
        "taxonomy", "terminology", "that", "the", "their", "then", "there",
        "therefore", "these", "they", "this", "those", "thus", "to",
        "traditionally", "type", "types", "under", "using", "various", "was",
        "we", "were", "when", "where", "which", "while", "with", "within",
        "without",
    }
)

#: Second words that look like an epithet but are ordinary English.  This
#: stops lines such as "Sumatera during January ..." from becoming treatments.
_SPECIES_STOPLIST = frozenset(
    {
        "about", "across", "after", "against", "all", "along", "also", "among",
        "and", "any", "are", "around", "before", "behind", "below", "beside",
        "between", "beyond", "both", "can", "could", "during", "each", "few",
        "for", "from", "had", "has", "have", "how", "into", "is", "just",
        "may", "might", "more", "most", "near", "not", "off", "on", "only",
        "onto", "or", "other", "out", "over", "per", "region", "should",
        "since", "some", "such", "than", "that", "the", "these", "those",
        "through", "to", "toward", "towards", "under", "upon", "very", "via",
        "was", "were", "when", "where", "which", "while", "who", "whom",
        "whose", "why", "will", "with", "within", "without", "would",
    }
)

_TERMINAL_RE = re.compile(
    r"^(references|literature cited|bibliography|acknowledge?ments?|"
    r"appendix|supplementary material|conflict of interest|funding|"
    r"data availability)\b",
    re.IGNORECASE,
)

#: A specimen paragraph ends when the next descriptive section starts.
_SECTION_CUT_RE = re.compile(
    r"(?im)^[ \t]*(?:diagnosis|description|etymology|habitat|distribution|"
    r"ecology|phenology|remarks?|notes?|discussion|conservation|taxonomy|"
    r"systematics|key|biology|hosts?|comments?|similar species|affinities|"
    r"figures?|tables?|references|acknowledge?ments?)\s*[:.\u2014\u2013\-]"
)

# --------------------------------------------------------------------- cues

_SPECIMEN_LABEL_RE = re.compile(
    r"(?im)^[ \t]*(?:"
    r"types?|type\s+(?:material|specimens?)|"
    r"holotype|isotype|paratype|syntype|lectotype|neotype|epitype|topotype|allotype|"
    r"(?:non-?type|other|additional)\s+(?:material|specimens?)|"
    r"(?:material|specimens?)(?:\s+(?:examined|studied))?|"
    r"(?:examined|studied)\s+(?:material|specimens?)|"
    r"studied\s+material|"
    r"(?:collection|specimen|species)\s+(?:data|records?)|collections?|"
    r"vouchers?|records?"
    r")\s*[:.\u2014\u2013\-]\s*"
)

_TYPE_WORD_RE = re.compile(
    r"\b(?P<status>holotype|isotype|paratype|syntype|lectotype|neotype|"
    r"epitype|topotype|allotype)\b",
    re.IGNORECASE,
)

_COUNT_RE = re.compile(
    r"\b(?P<count>\d{1,4})\s+"
    r"(?:specimens?|individuals?|males?|females?|sheets?|ex\.|plants?|examples?)\b",
    re.IGNORECASE,
)

_SEX_RE = re.compile(r"\b(?P<sex>males?|females?)\b", re.IGNORECASE)

_COLLECTOR_RE = re.compile(
    r"\b(?:leg\.?|coll\.?|legit|collected\s+by|collectors?)\s*[:\-]?\s*"
    r"(?P<who>[A-Z][A-Za-z.\-']*(?:\s+[A-Z][A-Za-z.\-']*){0,4})"
)

_COLLECTOR_CLAUSE_RE = re.compile(
    r"\b(?:leg\.?|coll\.?|legit|collected\s+by)\b[^;()]*", re.IGNORECASE
)

_COLLECTOR_NUMBER_RE = re.compile(r"\b[A-Z]{2,5}[- ]?\d{1,5}\b")

# --------------------------------------------------------------------- geo

_DECIMAL_COORD_RE = re.compile(
    r"(?P<lat>\d{1,3}(?:[.,]\d+)?)\s*(?:°|º|d)?\s*(?P<ns>[NS])"
    r"[,\s;]+"
    r"(?P<lon>\d{1,3}(?:[.,]\d+)?)\s*(?:°|º|d)?\s*(?P<ew>[EW])",
    re.IGNORECASE,
)

_DMS_COORD_RE = re.compile(
    r"(?P<latd>\d{1,3})\s*°\s*(?P<latm>\d{1,2})?\s*['′]?\s*"
    r"(?P<lats>\d{1,2}(?:\.\d+)?)?\s*[\"″]?\s*(?P<ns>[NS])"
    r"[,\s;]+"
    r"(?P<lond>\d{1,3})\s*°\s*(?P<lonm>\d{1,2})?\s*['′]?\s*"
    r"(?P<lons>\d{1,2}(?:\.\d+)?)?\s*[\"″]?\s*(?P<ew>[EW])",
    re.IGNORECASE,
)

_STATE_RE = re.compile(
    r"\b(?P<name>[A-Z][A-Za-z\-]+(?:\s+[A-Z][A-Za-z\-]+){0,2})\s+"
    r"(?:Province|Provinsi|Propinsi|Regency|Kabupaten|State|County|Region|"
    r"Oblast|Prefecture|Department|District)\b"
)

#: Small gazetteer: enough for common biodiversity papers, with an explicit
#: ``country_unknown`` flag when nothing matches.  Order is irrelevant.
_COUNTRIES: dict[str, tuple[str, str]] = {
    "indonesia": ("Indonesia", "ID"),
    "malaysia": ("Malaysia", "MY"),
    "singapore": ("Singapore", "SG"),
    "brunei": ("Brunei", "BN"),
    "thailand": ("Thailand", "TH"),
    "vietnam": ("Vietnam", "VN"),
    "viet nam": ("Vietnam", "VN"),
    "laos": ("Laos", "LA"),
    "cambodia": ("Cambodia", "KH"),
    "myanmar": ("Myanmar", "MM"),
    "burma": ("Myanmar", "MM"),
    "philippines": ("Philippines", "PH"),
    "timor-leste": ("Timor-Leste", "TL"),
    "east timor": ("Timor-Leste", "TL"),
    "papua new guinea": ("Papua New Guinea", "PG"),
    "india": ("India", "IN"),
    "sri lanka": ("Sri Lanka", "LK"),
    "bangladesh": ("Bangladesh", "BD"),
    "nepal": ("Nepal", "NP"),
    "bhutan": ("Bhutan", "BT"),
    "pakistan": ("Pakistan", "PK"),
    "china": ("China", "CN"),
    "taiwan": ("Taiwan", "TW"),
    "japan": ("Japan", "JP"),
    "south korea": ("South Korea", "KR"),
    "north korea": ("North Korea", "KP"),
    "mongolia": ("Mongolia", "MN"),
    "russia": ("Russia", "RU"),
    "russian federation": ("Russia", "RU"),
    "australia": ("Australia", "AU"),
    "new zealand": ("New Zealand", "NZ"),
    "united states": ("United States", "US"),
    "usa": ("United States", "US"),
    "canada": ("Canada", "CA"),
    "mexico": ("Mexico", "MX"),
    "brazil": ("Brazil", "BR"),
    "argentina": ("Argentina", "AR"),
    "chile": ("Chile", "CL"),
    "peru": ("Peru", "PE"),
    "colombia": ("Colombia", "CO"),
    "ecuador": ("Ecuador", "EC"),
    "venezuela": ("Venezuela", "VE"),
    "bolivia": ("Bolivia", "BO"),
    "paraguay": ("Paraguay", "PY"),
    "uruguay": ("Uruguay", "UY"),
    "costa rica": ("Costa Rica", "CR"),
    "panama": ("Panama", "PA"),
    "guatemala": ("Guatemala", "GT"),
    "honduras": ("Honduras", "HN"),
    "nicaragua": ("Nicaragua", "NI"),
    "el salvador": ("El Salvador", "SV"),
    "belize": ("Belize", "BZ"),
    "cuba": ("Cuba", "CU"),
    "jamaica": ("Jamaica", "JM"),
    "haiti": ("Haiti", "HT"),
    "dominican republic": ("Dominican Republic", "DO"),
    "puerto rico": ("Puerto Rico", "PR"),
    "south africa": ("South Africa", "ZA"),
    "kenya": ("Kenya", "KE"),
    "tanzania": ("Tanzania", "TZ"),
    "uganda": ("Uganda", "UG"),
    "ethiopia": ("Ethiopia", "ET"),
    "nigeria": ("Nigeria", "NG"),
    "ghana": ("Ghana", "GH"),
    "cameroon": ("Cameroon", "CM"),
    "madagascar": ("Madagascar", "MG"),
    "mozambique": ("Mozambique", "MZ"),
    "zimbabwe": ("Zimbabwe", "ZW"),
    "zambia": ("Zambia", "ZM"),
    "botswana": ("Botswana", "BW"),
    "namibia": ("Namibia", "NA"),
    "angola": ("Angola", "AO"),
    "democratic republic of the congo": ("DR Congo", "CD"),
    "congo": ("Congo", "CG"),
    "egypt": ("Egypt", "EG"),
    "morocco": ("Morocco", "MA"),
    "algeria": ("Algeria", "DZ"),
    "tunisia": ("Tunisia", "TN"),
    "libya": ("Libya", "LY"),
    "sudan": ("Sudan", "SD"),
    "senegal": ("Senegal", "SN"),
    "ivory coast": ("Ivory Coast", "CI"),
    "spain": ("Spain", "ES"),
    "portugal": ("Portugal", "PT"),
    "france": ("France", "FR"),
    "germany": ("Germany", "DE"),
    "italy": ("Italy", "IT"),
    "greece": ("Greece", "GR"),
    "turkey": ("Turkey", "TR"),
    "united kingdom": ("United Kingdom", "GB"),
    "uk": ("United Kingdom", "GB"),
    "ireland": ("Ireland", "IE"),
    "netherlands": ("Netherlands", "NL"),
    "belgium": ("Belgium", "BE"),
    "switzerland": ("Switzerland", "CH"),
    "austria": ("Austria", "AT"),
    "poland": ("Poland", "PL"),
    "czech republic": ("Czech Republic", "CZ"),
    "slovakia": ("Slovakia", "SK"),
    "hungary": ("Hungary", "HU"),
    "romania": ("Romania", "RO"),
    "bulgaria": ("Bulgaria", "BG"),
    "serbia": ("Serbia", "RS"),
    "croatia": ("Croatia", "HR"),
    "slovenia": ("Slovenia", "SI"),
    "ukraine": ("Ukraine", "UA"),
    "belarus": ("Belarus", "BY"),
    "lithuania": ("Lithuania", "LT"),
    "latvia": ("Latvia", "LV"),
    "estonia": ("Estonia", "EE"),
    "finland": ("Finland", "FI"),
    "sweden": ("Sweden", "SE"),
    "norway": ("Norway", "NO"),
    "denmark": ("Denmark", "DK"),
    "iceland": ("Iceland", "IS"),
    "saudi arabia": ("Saudi Arabia", "SA"),
    "yemen": ("Yemen", "YE"),
    "oman": ("Oman", "OM"),
    "united arab emirates": ("United Arab Emirates", "AE"),
    "qatar": ("Qatar", "QA"),
    "kuwait": ("Kuwait", "KW"),
    "iraq": ("Iraq", "IQ"),
    "iran": ("Iran", "IR"),
    "israel": ("Israel", "IL"),
    "jordan": ("Jordan", "JO"),
    "lebanon": ("Lebanon", "LB"),
    "syria": ("Syria", "SY"),
    "afghanistan": ("Afghanistan", "AF"),
    "kazakhstan": ("Kazakhstan", "KZ"),
    "uzbekistan": ("Uzbekistan", "UZ"),
    "turkmenistan": ("Turkmenistan", "TM"),
    "kyrgyzstan": ("Kyrgyzstan", "KG"),
    "tajikistan": ("Tajikistan", "TJ"),
    "georgia": ("Georgia", "GE"),
    "armenia": ("Armenia", "AM"),
    "azerbaijan": ("Azerbaijan", "AZ"),
}

_ISLANDS: dict[str, tuple[str, str]] = {
    "sumatera": ("Sumatera", "Greater Sunda Islands"),
    "sumatra": ("Sumatera", "Greater Sunda Islands"),
    "java": ("Java", "Greater Sunda Islands"),
    "borneo": ("Borneo", "Greater Sunda Islands"),
    "kalimantan": ("Borneo", "Greater Sunda Islands"),
    "bali": ("Bali", "Lesser Sunda Islands"),
    "lombok": ("Lombok", "Lesser Sunda Islands"),
    "sumbawa": ("Sumbawa", "Lesser Sunda Islands"),
    "flores": ("Flores", "Lesser Sunda Islands"),
    "sumba": ("Sumba", "Lesser Sunda Islands"),
    "timor": ("Timor", "Lesser Sunda Islands"),
    "sulawesi": ("Sulawesi", ""),
    "papua": ("Papua", ""),
    "new guinea": ("New Guinea", ""),
    "madagascar": ("Madagascar", ""),
    "luzon": ("Luzon", ""),
    "mindanao": ("Mindanao", ""),
    "palawan": ("Palawan", ""),
    "taiwan": ("Taiwan", ""),
    "sri lanka": ("Sri Lanka", ""),
}

# --------------------------------------------------------------------- dates

_ROMAN_MONTHS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6,
    "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12,
}

_MONTH_NAMES = {
    "jan": 1, "january": 1, "januari": 1,
    "feb": 2, "february": 2, "februari": 2,
    "mar": 3, "march": 3, "maret": 3,
    "apr": 4, "april": 4,
    "may": 5, "mei": 5,
    "jun": 6, "june": 6, "juni": 6,
    "jul": 7, "july": 7, "juli": 7,
    "aug": 8, "august": 8, "agustus": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "oktober": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12, "desember": 12,
}

_MONTH_PATTERN = (
    r"jan(?:uary|uari)?|feb(?:ruary|ruari)?|mar(?:ch|et)?|apr(?:il)?|may|mei|"
    r"jun(?:e|i)?|jul(?:y|i)?|aug(?:ust)?|agustus|sep(?:t|tember)?|"
    r"oct(?:ober)?|oktober|nov(?:ember)?|dec(?:ember)?|desember"
)

_DATE_ISO_RE = re.compile(
    r"\b(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})\b"
)
_DATE_ROMAN_RE = re.compile(
    r"\b(?P<day>\d{1,2})[.\-/]"
    r"(?P<month>xii|xi|ix|viii|vii|vi|v|iv|iii|ii|x|i)[.\-/]"
    r"(?P<year>\d{2,4})\b",
    re.IGNORECASE,
)
_DATE_NAME_RE = re.compile(
    r"\b(?P<day>\d{1,2})\s+(?P<month>" + _MONTH_PATTERN + r")\.?,?\s+"
    r"(?P<year>\d{4})\b",
    re.IGNORECASE,
)

# --------------------------------------------------------------------- inst

_PAREN_INST_RE = re.compile(r"\((?P<code>[A-Z][A-Z0-9&\-]{1,6})[!.]?\)")
_BANG_INST_RE = re.compile(r"\b(?P<code>[A-Z]{2,6})!")

_KNOWN_INSTITUTIONS = frozenset(
    {
        "A", "AD", "AK", "B", "BM", "BO", "BRI", "BR", "C", "CANB", "CDML",
        "CHR", "E", "F", "G", "GH", "GOET", "HAL", "HBG", "K", "L", "LE",
        "M", "MA", "MEL", "MICH", "MO", "MNHN", "NHM", "NHMW", "NSW", "NY",
        "NZFRI", "P", "PERTH", "PRC", "RIO", "S", "SING", "US", "W", "WELT",
        "WU", "Z", "ZMB", "ZT", "MZB",
    }
)

_INSTITUTION_STOPLIST = frozenset(
    {
        "DNA", "DOI", "GPS", "IUCN", "PDF", "RAS", "RED", "SP", "UK", "USA",
        "USSR", "WGS", "WGS84", "WWW",
    }
)


# ===================================================================== public


@dataclass
class Treatment:
    """A species heading plus the lines that belong to it."""

    name: str
    authorship: str
    rank: str
    lines: list[str]
    start_line: int


def segment_treatments(markdown: str) -> list[Treatment]:
    """Split Markdown into species treatments using binomial headings."""
    treatments: list[Treatment] = []
    current: Treatment | None = None

    for index, raw in enumerate(markdown.splitlines()):
        cleaned = _clean_line(raw)
        if current is not None and _TERMINAL_RE.match(cleaned):
            treatments.append(current)
            current = None
            break

        heading = _match_heading(raw)
        if heading is not None:
            if current is not None:
                treatments.append(current)
            current = Treatment(
                name=heading["name"],
                authorship=heading["authorship"],
                rank=heading["rank"],
                lines=[],
                start_line=index,
            )
            continue

        if current is not None:
            current.lines.append(raw)

    if current is not None:
        treatments.append(current)
    return treatments


def extract_records(markdown: str) -> tuple[list[dict[str, str]], list[str]]:
    """Return ``(records, warnings)`` for every treatment with specimen data."""
    treatments = segment_treatments(markdown)
    records: list[dict[str, str]] = []
    seen: set[str] = set()

    for treatment in treatments:
        block = "\n".join(treatment.lines).strip()
        if not block:
            continue
        specimen_text = _pick_specimen_text(block)
        if specimen_text is None:
            continue
        key = treatment.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        records.append(_build_record(treatment, specimen_text))

    for index, record in enumerate(records, start=1):
        record["occurrenceID"] = f"STRUCT-{index:04d}"

    warnings: list[str] = []
    if treatments and not records:
        warnings.append(
            f"Ditemukan {len(treatments)} heading spesies, tetapi tidak ada "
            "blok spesimen yang cukup kuat untuk diekstrak."
        )
    if records:
        warnings.append(
            f"Ekstraksi struktural menemukan {len(records)} baris dari "
            "heading binomial + blok spesimen."
        )
    return records, warnings


# ===================================================================== heading


def _clean_line(line: str) -> str:
    text = line.replace("\u00a0", " ").strip()
    text = _MARKDOWN_PREFIX_RE.sub("", text).strip()
    match = _ITALIC_WRAP_RE.match(text)
    if match:
        text = match.group("body").strip()
    return text


def _match_heading(line: str) -> dict[str, str] | None:
    text = _clean_line(line)
    if not text or len(text) > 140:
        return None

    match = _BINOMIAL_RE.match(text)
    if not match:
        return None

    genus = match.group("genus")
    if genus.casefold() in _GENUS_STOPLIST:
        return None
    if match.group("species").casefold() in _SPECIES_STOPLIST:
        return None

    rest = match.group("rest").strip()
    # A real heading continues with an author, a parenthetical authority, a
    # nomenclatural act, or nothing.  A sentence continues with a lowercase
    # word; a metadata label continues with a colon ("Academic editor: ...").
    if rest:
        allowed_act = rest.startswith(
            ("sp.", "comb.", "stat.", "syn.", "nom.", "subsp.", "var.", "f.")
        )
        allowed_author = rest[0].isupper() or rest[0] in "(["
        if not (allowed_act or allowed_author):
            return None

    if text.endswith(".") and len(text.split()) > 8 and not rest.lower().startswith(
        ("sp.", "comb.", "stat.", "syn.", "nom.")
    ):
        return None

    rank = "species"
    if match.group("infra_rank"):
        rank = {
            "subsp.": "subspecies",
            "var.": "variety",
            "f.": "form",
        }[match.group("infra_rank")]

    return {
        "name": f"{genus} {match.group('species')}",
        "authorship": _clean_authorship(rest),
        "rank": rank,
    }


def _clean_authorship(rest: str) -> str:
    value = rest.strip(" ,;.")
    value = re.sub(
        r"\b(?:sp|comb|stat|syn|nom)\.\s*nov\.?", "", value, flags=re.IGNORECASE
    )
    value = re.sub(r"\s+", " ", value)
    return value.strip(" ,;.")


# ===================================================================== cues


def _pick_specimen_text(block: str) -> str | None:
    """Choose the paragraph inside a treatment that carries specimen data."""
    matches = list(_SPECIMEN_LABEL_RE.finditer(block))
    candidates: list[tuple[str, str]] = []

    if matches:
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(block)
            candidates.append((match.group(0), block[match.end():end]))
    else:
        candidates = [("", part) for part in re.split(r"\n\s*\n", block)]

    best_text: str | None = None
    best_score = -1
    for label, segment in candidates:
        candidate = _cut_at_section(segment).strip()
        # A specimen paragraph is short.  A multi-section chunk means the
        # segmentation failed; never treat prose as one giant locality.
        limit = 4000 if label else 2000
        if not candidate or len(candidate) > limit:
            continue
        score = _cue_score(candidate, has_label=bool(label))
        if score > best_score:
            best_score = score
            best_text = candidate

    # Without a label the evidence must be stronger: an incidental date or
    # place name in the abstract is not a specimen record.
    min_score = 3 if matches else 5
    if best_score < min_score or not best_text:
        return None
    return best_text


def _cut_at_section(text: str) -> str:
    match = _SECTION_CUT_RE.search(text)
    if match:
        return text[: match.start()]
    return text


def _cue_score(text: str, *, has_label: bool) -> int:
    if not text.strip():
        return 0
    score = 3 if has_label else 0
    if _parse_coordinates(text) is not None:
        score += 2
    if _parse_date(text) is not None:
        score += 2
    if _COLLECTOR_RE.search(text):
        score += 2
    if _extract_institution(text):
        score += 1
    if _COLLECTOR_NUMBER_RE.search(text):
        score += 1
    if _COUNT_RE.search(text):
        score += 1
    if _TYPE_WORD_RE.search(text):
        score += 1
    return score


# ===================================================================== record


def _build_record(treatment: Treatment, specimen_text: str) -> dict[str, str]:
    record = empty_record()
    record["scientificName"] = treatment.name
    record["scientificNameAuthorship"] = treatment.authorship
    record["taxonRank"] = treatment.rank
    record["basisOfRecord"] = "PreservedSpecimen"
    record["verbatimLocality"] = _collapse(specimen_text)

    flags: set[str] = {"generic_adapter", "unverified_format", "structural_extraction"}

    coordinates = _parse_coordinates(specimen_text)
    if coordinates is not None:
        latitude, longitude, verbatim = coordinates
        record["decimalLatitude"] = _format_decimal(latitude)
        record["decimalLongitude"] = _format_decimal(longitude)
        record["verbatimCoordinates"] = verbatim
    else:
        flags.add("missing_coordinates")

    date = _parse_date(specimen_text)
    if date is not None:
        iso_date, verbatim, year = date
        record["date"] = iso_date
        record["verbatimDate"] = verbatim
        record["year"] = year
    else:
        flags.add("missing_date")

    collector = _COLLECTOR_RE.search(specimen_text)
    if collector:
        record["recordedBy"] = _collapse(collector.group("who")).strip(" ,;.")
    else:
        flags.add("missing_collector")

    institution = _extract_institution(specimen_text)
    if institution:
        record["institutionCode"] = institution

    count = _COUNT_RE.search(specimen_text)
    if count:
        record["individualCount"] = count.group("count")

    sexes = _extract_sex(specimen_text)
    if sexes:
        record["sex"] = sexes

    type_match = _TYPE_WORD_RE.search(specimen_text)
    if type_match:
        status = type_match.group("status").lower()
        record["typeStatus"] = status.capitalize()
        record["typeStatusVerbatim"] = type_match.group("status")

    if record["typeStatus"].casefold() == "holotype" and not record["individualCount"]:
        record["individualCount"] = "1"
        flags.add("count_inferred_from_holotype")

    country = _find_country(specimen_text)
    if country is not None:
        record["country"], record["countryID"] = country
    else:
        flags.add("country_unknown")

    state = _STATE_RE.search(specimen_text)
    if state:
        record["stateProvince"] = state.group("name").strip()

    island = _find_island(specimen_text)
    if island is not None:
        record["island"], record["islandGroup"] = island

    record["locality"] = _derive_locality(
        specimen_text,
        record.get("verbatimCoordinates", ""),
        record.get("verbatimDate", ""),
    )
    if not record["locality"]:
        flags.add("locality_unknown")

    filled = sum(
        1
        for column in COLUMNS
        if column not in {"qc_flags"} and record.get(column)
    )
    flags.add(f"completeness:{filled}/28")
    if filled < 20:
        flags.add("partial_row")

    record["qc_flags"] = "; ".join(sorted(flags))
    return record


# ===================================================================== fields


def _parse_coordinates(text: str) -> tuple[float, float, str] | None:
    match = _DECIMAL_COORD_RE.search(text)
    if match:
        latitude = _to_float(match.group("lat"))
        longitude = _to_float(match.group("lon"))
        if match.group("ns").upper() == "S":
            latitude = -abs(latitude)
        else:
            latitude = abs(latitude)
        if match.group("ew").upper() == "W":
            longitude = -abs(longitude)
        else:
            longitude = abs(longitude)
        if -90 <= latitude <= 90 and -180 <= longitude <= 180:
            return latitude, longitude, match.group(0).strip()

    match = _DMS_COORD_RE.search(text)
    if match:
        latitude = (
            _to_float(match.group("latd"))
            + _to_float(match.group("latm") or 0) / 60
            + _to_float(match.group("lats") or 0) / 3600
        )
        longitude = (
            _to_float(match.group("lond"))
            + _to_float(match.group("lonm") or 0) / 60
            + _to_float(match.group("lons") or 0) / 3600
        )
        if match.group("ns").upper() == "S":
            latitude = -latitude
        if match.group("ew").upper() == "W":
            longitude = -longitude
        if -90 <= latitude <= 90 and -180 <= longitude <= 180:
            return latitude, longitude, match.group(0).strip()

    return None


def _to_float(value: str) -> float:
    return float(value.replace(",", "."))


def _format_decimal(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text if text not in {"", "-0"} else "0"


def _parse_date(text: str) -> tuple[str, str, str] | None:
    match = _DATE_ISO_RE.search(text)
    if match:
        year, month, day = (
            int(match.group("year")),
            int(match.group("month")),
            int(match.group("day")),
        )
        if _valid_date(year, month, day):
            return (
                f"{year:04d}-{month:02d}-{day:02d}",
                match.group(0),
                f"{year:04d}",
            )

    match = _DATE_ROMAN_RE.search(text)
    if match:
        month = _ROMAN_MONTHS.get(match.group("month").lower())
        day = int(match.group("day"))
        year = _expand_year(match.group("year"))
        if month and _valid_date(year, month, day):
            return (
                f"{year:04d}-{month:02d}-{day:02d}",
                match.group(0),
                f"{year:04d}",
            )

    match = _DATE_NAME_RE.search(text)
    if match:
        month = _MONTH_NAMES.get(match.group("month").lower().rstrip("."))
        day = int(match.group("day"))
        year = int(match.group("year"))
        if month and _valid_date(year, month, day):
            return (
                f"{year:04d}-{month:02d}-{day:02d}",
                match.group(0),
                f"{year:04d}",
            )

    return None


def _expand_year(value: str) -> int:
    year = int(value)
    if len(value) == 4:
        return year
    return 1900 + year if year > 30 else 2000 + year


def _valid_date(year: int, month: int, day: int) -> bool:
    return 1800 <= year <= 2100 and 1 <= month <= 12 and 1 <= day <= 31


def _extract_sex(text: str) -> str:
    found = {match.group("sex").lower().rstrip("s") for match in _SEX_RE.finditer(text)}
    if "♂" in text:
        found.add("male")
    if "♀" in text:
        found.add("female")
    if not found:
        return ""
    return "; ".join(sorted(found))


def _extract_institution(text: str) -> str:
    for match in _PAREN_INST_RE.finditer(text):
        code = match.group("code").upper()
        if code in _INSTITUTION_STOPLIST:
            continue
        if code in _KNOWN_INSTITUTIONS or len(code) <= 5:
            return code

    for match in _BANG_INST_RE.finditer(text):
        code = match.group("code").upper()
        if code in _INSTITUTION_STOPLIST:
            continue
        if code in _KNOWN_INSTITUTIONS:
            return code

    # Free-text matching is only safe for longer codes: a lone "A" or "US"
    # would match ordinary words in every paragraph.
    for code in _KNOWN_INSTITUTIONS:
        if len(code) < 3:
            continue
        if re.search(rf"\b{re.escape(code)}\b", text):
            return code
    return ""


def _find_country(text: str) -> tuple[str, str] | None:
    lowered = text.casefold()
    for name, (canonical, code) in _COUNTRIES.items():
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            return canonical, code
    return None


def _find_island(text: str) -> tuple[str, str] | None:
    lowered = text.casefold()
    for name, (canonical, group) in _ISLANDS.items():
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            return canonical, group
    return None


def _derive_locality(
    text: str, coordinate_text: str, date_text: str
) -> str:
    value = text
    for fragment in (coordinate_text, date_text):
        if fragment:
            value = value.replace(fragment, " ")
    value = _COLLECTOR_CLAUSE_RE.sub(" ", value)
    value = _PAREN_INST_RE.sub(" ", value)
    value = re.sub(
        r"\([^)]*\b(?:holotype|isotype|paratype|syntype|lectotype|neotype|"
        r"topotype|allotype)\b[^)]*\)",
        " ",
        value,
        flags=re.IGNORECASE,
    )
    value = _TYPE_WORD_RE.sub(" ", value)
    value = _COLLECTOR_NUMBER_RE.sub(" ", value)
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s+([,;.:])", r"\1", value)
    value = re.sub(r"([,;:])\s*[,;:]+", r"\1", value)
    value = value.strip(" ,;.:-")
    return value


# ===================================================================== util


def parse_coordinates_text(text: str) -> tuple[float, float, str] | None:
    """Public wrapper used by the optional LLM validator."""
    return _parse_coordinates(text)


def parse_date_text(text: str) -> tuple[str, str, str] | None:
    """Public wrapper used by the optional LLM validator."""
    return _parse_date(text)


#: Public aliases so the LLM validator applies the same stop-lists as the
#: structural heading detector.
GENUS_STOPLIST = _GENUS_STOPLIST
SPECIES_STOPLIST = _SPECIES_STOPLIST


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


__all__ = [
    "GENUS_STOPLIST",
    "SPECIES_STOPLIST",
    "Treatment",
    "extract_records",
    "parse_coordinates_text",
    "parse_date_text",
    "segment_treatments",
]
