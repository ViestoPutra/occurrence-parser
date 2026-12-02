#!/usr/bin/env python3
"""Extract specimen occurrences from readable Markdown into a 29-column Darwin Core-like table.

The input can be a matching occurrence table or taxonomic treatments with specimen/material
sections. Optional YAML front matter keys ``paper_id``, ``publishedIn``, and
``associatedReferences`` provide paper-specific metadata.
"""
import re, sys, csv
from pathlib import Path
from collections import OrderedDict

SRC = sys.argv[1] if len(sys.argv) > 1 else "paper.md"
OUT = sys.argv[2] if len(sys.argv) > 2 else "occurrences"

PUBLISHED_IN = ("Hulcr, J., & Cognato, A. I. (2013). Xyleborini of New Guinea, a taxonomic monograph "
                "(Coleoptera: Curculionidae: Scolytinae). Thomas Say Publications in Entomology: Monographs. "
                "Entomological Society of America.")
COLUMNS = ["occurrenceID","basisOfRecord","scientificName","scientificNameAuthorship","taxonRank","typeStatus",
           "typeStatusVerbatim","sex","individualCount","locality","verbatimLocality","decimalLatitude",
           "decimalLongitude","verbatimCoordinates","coordinateUncertaintyInMeters","georeferenceRemarks","date",
           "verbatimDate","year","recordedBy","island","islandGroup","stateProvince","country","countryID",
           "institutionCode","publishedIn","associatedReferences","qc_flags"]

# ----------------------------------------------------------------- 1. cleaning
RUNNING_HEAD = re.compile(r"^(\d{1,3}|Xyleborini of New Guinea|[A-Z][a-z]+ (?:[A-Z][\w.\-]*)(?: (?:and|et|[A-Z][\w.\-]*))*)$")

def clean(raw):
    pages = raw.split("\f")
    out = []
    for pg in pages:
        lines = pg.split("\n")
        # drop running heads / page numbers among the first non-blank lines of a page
        seen = 0
        for i, l in enumerate(lines):
            if not l.strip():
                continue
            if seen < 4 and RUNNING_HEAD.match(l.strip()) and not l.strip().startswith(("Taxonomic Treatment","References Cited","Checklist")):
                lines[i] = ""
                seen += 1
            else:
                break
        out.append("\n".join(lines))
    t = "\n".join(out)
    t = re.sub(r"\[Q ?\d+\]", "", t)                       # reviewer query artefacts
    t = t.replace("“", '"').replace("”", '"').replace("’", "'")
    t = re.sub(r"(\w)- ?\n([a-z])", r"\1\2", t)             # de-hyphenate line breaks
    t = re.sub(r"(\d), (\d{3})(?= ?(?:ft|m)\b|[\u2013-]\d)", r"\1,\2", t)    # "1, 350 ft" -> "1,350 ft"
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"(\d), (\d{3})(?= ?(?:ft|m)\b|[\u2013-]\d)", r"\1,\2", t)   # elevations: "1, 350 ft" -> "1,350 ft"
    t = re.sub(r"(?<=[.)])[ ]+(?=(?:Type|Non-?[Tt]ype|Other Examined|Examined)\s+(?:Material|Specimens)\.\s)", "\n", t)
    t = re.sub(r"(?<=[.)])[ ]+(?=Specimens\s+Examined\.\s)", "\n", t)
    return t

# ----------------------------------------------------------------- 2. species list from checklist
def load_checklist(lines):
    candidates = []
    for start, line in enumerate(lines):
        if not re.match(r"^\s*(?:Checklist|Species list)\b", heading_text(line), re.I):
            continue
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(r"^\s*Taxonomic Treatment\b", heading_text(lines[i]), re.I)), None)
        if end is None:
            continue
        sp = OrderedDict()
        for raw_line in lines[start + 1:end]:
            line_text = heading_text(raw_line).strip()
            match = re.match(r"^([A-Z][a-z]+) ([a-z][a-z\-]*) (.+)$", line_text)
            if not match:
                continue
            genus, epithet, rest = match.groups()
            if genus in {"Checklist", "Species"}:
                continue
            rest = re.sub(r"\*|\[Q ?\d+\]", "", rest).strip()
            sp[(genus, epithet)] = rest
        if sp:
            candidates.append((len(sp), start, sp, end))
    if not candidates:
        return None
    _, _, species, end = max(candidates, key=lambda candidate: (candidate[0], candidate[1]))
    return species, end

def heading_text(line):
    return re.sub(r"^\s{0,3}#{1,6}\s*", "", line).strip().strip("*_` ")

def fmt_author(rest):
    if "sp. n." in rest:
        return "Hulcr & Cognato, 2013", True
    r = re.sub(r"\s*(comb\.|stat\.|syn\.|nom\.) ?n\.?", "", rest).strip()
    m = re.match(r"^\(?([^()]*?)[ ,]*?(\d{4}[a-z]?)\)?$", r)
    if m:
        a, y = m.groups()
        a = a.strip().replace(" and ", " & ")
        return (f"({a}, {y})" if r.startswith("(") else f"{a}, {y}"), False
    return r, False

def parse_occurrence_table(lines):
    for i, line in enumerate(lines):
        if "|" not in line:
            continue
        header = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not set(COLUMNS).issubset(header):
            continue
        if i + 1 >= len(lines):
            continue
        separator = [cell.strip() for cell in lines[i + 1].strip().strip("|").split("|")]
        if len(separator) != len(header) or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in separator):
            continue
        records = []
        for row_line in lines[i + 2:]:
            if "|" not in row_line:
                break
            values = [cell.strip() for cell in row_line.strip().strip("|").split("|")]
            if len(values) != len(header):
                break
            source_row = dict(zip(header, values))
            records.append({column: source_row.get(column, "") for column in COLUMNS})
        return records
    return None

def read_front_matter(lines):
    if not lines or lines[0].strip() != "---":
        return {}
    metadata = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        match = re.match(r"^\s*(paper_id|publishedIn|associatedReferences)\s*:\s*(.*?)\s*$", line, re.I)
        if match:
            metadata[match.group(1).lower()] = match.group(2).strip("\"'")
    return metadata

def write_output(rows):
    with open(OUT + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with open(OUT + ".md", "w", encoding="utf8") as f:
        f.write("| " + " | ".join(COLUMNS) + " |\n| " + " | ".join(["---"] * len(COLUMNS)) + " |\n")
        for row in rows:
            f.write("| " + " | ".join(str(row[column]).replace("|", "/") for column in COLUMNS) + " |\n")

def find_treatment_headings(lines, start, end):
    candidates = []
    for i in range(start, end):
        text = heading_text(lines[i])
        if LABEL.match(text) or STOP.match(text):
            continue
        match = re.match(r"^([A-Z][a-z]+) ([a-z][a-z\-]*)\b(.*)$", text)
        if not match:
            continue
        if lines[i].strip().startswith("#") or (i == 0 or not lines[i - 1].strip()):
            candidates.append((i, *match.groups()))
    return candidates

# ----------------------------------------------------------------- 3. geography
COUNTRIES = {"Papua New Guinea":"PG","Indonesia":"ID","Malaysia":"MY","Australia":"AU","Thailand":"TH",
 "Philippines":"PH","Sri Lanka":"LK","Fiji":"FJ","Japan":"JP","Taiwan":"TW","China":"CN","India":"IN",
 "Vietnam":"VN","Solomon Islands":"SB","Vanuatu":"VU","New Caledonia":"NC","Samoa":"WS","Brazil":"BR",
 "USA":"US","Singapore":"SG","Myanmar":"MM","Nepal":"NP","Laos":"LA","Cambodia":"KH","Brunei":"BN",
 "Kenya":"KE","Cameroon":"CM","Costa Rica":"CR","Hawaii":"US","Madagascar":"MG","South Africa":"ZA"}
PNG_PROV = {"Morobe","Madang","Oro","Chimbu","Simbu","Gulf","Western","Eastern Highlands","Western Highlands",
 "Southern Highlands","East Sepik","West Sepik","Sandaun","Central","Milne Bay","West New Britain","East New Britain",
 "Manus","New Ireland","Bougainville","Northern","Enga","Hela","Jiwaka","Western Province","Northern Province"}
IDN_PROV = {"West Papua","Papua","Irian Jaya","Maluku","North Sulawesi","West Java","East Java","Aceh"}
MY_STATES = {"Sarawak","Sabah","Selangor","Pahang","Johor","Perak"}
ISLANDS = {"New Guinea":None,"New Britain":"PG","New Ireland":"PG","Manus":"PG","Java":"ID","Sumatra":"ID",
 "Sulawesi":"ID","Celebes":"ID","Ceram":"ID","Seram":"ID","Misool":"ID","Halmahera":"ID","Bali":"ID","Borneo":None,
 "Ambon":"ID","Buru":"ID","Waigeo":"ID","Biak":"ID","Mindanao":"PH","Luzon":"PH","Sumba":"ID","Timor":None,
 "Lombok":"ID","Flores":"ID","Taiwan":"TW","Kalimantan":"ID","Bougainville":"PG","Guadalcanal":"SB","Fiji":None}
ISLAND_GROUP = {"New Britain":"Bismarck Archipelago","New Ireland":"Bismarck Archipelago","Manus":"Bismarck Archipelago"}
INST_RE = re.compile(r"\b[A-Z]{3,6}\b")
INST_FIX = {"MSCU": "MSUC"}   # typo found in the source text
NOT_INST = {"USA","NHMW"} - {"NHMW"}   # NHMW is an institution; USA is a country
TYPE_WORDS = r"(?:holotype|lectotype|paralectotype|paratypes?|syntypes?|co-?types?|allotype|neotype|topotypes?|non-?types?)"

def lvl(tok):
    t = tok.strip().strip('"').strip()
    b = re.sub(r"\s+(Island|Is\.|Isl\.)$", "", t)
    if t in COUNTRIES: return "country", t
    if b in ISLANDS: return "island", b
    if re.search(r"(Province|Prov\.|District)$", t): return "province", re.sub(r"\s*(Prov\.)$", " Province", t)
    if t in PNG_PROV or t in IDN_PROV or t in MY_STATES: return "province", t
    return "locality", t

def new_state(): return {"country":"","island":"","province":"","locality":""}
ORDER = ["country","island","province","locality"]

def apply_geo(state, geo, flags):
    """update inherited geography state from a comma-separated geo string; returns new state"""
    st = dict(state)
    geo = geo.replace(": ", ", ").replace("Paupa ", "Papua ")
    toks = [t.strip() for t in re.split(r"(?<!\d),\s*|,\s*(?!\d{3}\b)", geo) if t and t.strip()]
    if not toks: return st
    first, fval = lvl(toks[0])
    cut = ORDER.index(first)
    cur = COUNTRIES.get(st["country"], "")
    if first == "island" and ISLANDS.get(fval) != cur:
        cut = 0                      # island not clearly inside the inherited country (e.g. "New Guinea") -> restart
    elif first == "province":
        pc = "PG" if fval in PNG_PROV or fval.replace(" Province", "") in PNG_PROV else "ID" if fval in IDN_PROV else "MY" if fval in MY_STATES else None
        if pc and cur and pc != cur: cut = 0
    for k in ORDER[cut:]: st[k] = ""
    loc = []
    n_island = 0
    for t in toks:
        k, v = lvl(t)
        if loc or k == "locality":
            loc.append(v); continue
        if k == "island":
            n_island += 1
            st["island"] = v
        else:
            st[k] = v
    if n_island > 1: flags.add("multiple_island_tokens")
    if loc: st["locality"] = ", ".join(loc)
    if re.match(r"^(no label|(specific )?locality not given|no specific locality|no (other )?data\b.*)$", st["locality"], re.I):
        st["locality"] = ""; flags.add("locality_not_given")
    return st

def finalize_geo(st, flags):
    st = dict(st)
    if not st["country"]:
        if st["province"] in PNG_PROV or st["province"].replace(" Province","") in PNG_PROV:
            st["country"] = "Papua New Guinea"; flags.add("country_inferred_from_province")
        elif st["province"] in IDN_PROV:
            st["country"] = "Indonesia"; flags.add("country_inferred_from_province")
        elif st["province"] in MY_STATES:
            st["country"] = "Malaysia"; flags.add("country_inferred_from_province")
        elif st["island"] and ISLANDS.get(st["island"]):
            c = ISLANDS[st["island"]]
            st["country"] = next(k for k, v in COUNTRIES.items() if v == c); flags.add("country_inferred_from_island")
        else:
            flags.add("country_unknown")
    return st

# ----------------------------------------------------------------- 4. coordinates
COORD = re.compile(r"(\d{1,3})°\s?(\d{1,2}(?:\.\d+)?)?[′']?\s?(?:(\d{1,2}(?:\.\d+)?)[″\"]?)?\s?([NS]),?\s*(\d{1,3})°\s?(\d{1,2}(?:\.\d+)?)?[′']?\s?(?:(\d{1,2}(?:\.\d+)?)[″\"]?)?\s?([EW])")
def parse_coords(text):
    m = COORD.search(text)
    if not m: return None
    d1, m1, s1, h1, d2, m2, s2, h2 = m.groups()
    lat = int(d1) + float(m1 or 0)/60 + float(s1 or 0)/3600
    lon = int(d2) + float(m2 or 0)/60 + float(s2 or 0)/3600
    if h1 == "S": lat = -lat
    if h2 == "W": lon = -lon
    return round(lat, 5), round(lon, 5), m.group(0), m.span()

# ----------------------------------------------------------------- 5. info parenthesis "(2, BMNH)"
def parse_info(info):
    """returns list of dicts {count,typeStatus,sex,inst} and extra flags"""
    flags = set(); out = []
    info = info.strip()
    det = re.search(r"\bdet\.?\s+([A-Z][\w.\- ]+?)(?:,|$)", info)
    if det:
        flags.add("determined_by:" + det.group(1).strip())
        info = info.replace(det.group(0), ",").strip(", ")
    pairs = re.findall(r"(?:^|,\s*)(\d+),\s*([A-Z]{3,6})\b", info)
    if len(pairs) >= 2 and ";" not in info:
        info = "; ".join(f"{n}, {i}" for n, i in pairs)
    groups = [g.strip() for g in info.split(";") if g.strip()]
    for g in groups:
        insts = [x for x in INST_RE.findall(g) if x not in {"USA"}]
        for bad, good in INST_FIX.items():
            if bad in insts:
                insts = [good if x == bad else x for x in insts]; flags.add(f"institution_code_corrected:{bad}->{good}")
        head = INST_RE.sub("", g)
        head = re.sub(r"\band\b(?=\s*,|\s*$)", "", head).strip(" ,")
        parts = re.split(r"\s+and\s+", head)
        rows = []
        for p in parts:
            p = p.strip(" ,")
            if not p: continue
            cnt = re.search(r"\b(\d+)\b", p)
            tw = re.search(TYPE_WORDS, p, re.I)
            sex = "male" if re.search(r"\bmale\b", p) and not re.search(r"female", p) else ("female" if "female" in p else "")
            n = int(cnt.group(1)) if cnt else (1 if (re.match(r"^(a|an|one)\b", p) or (tw and not tw.group(0).endswith("s"))) else None)
            ts = tw.group(0).lower() if tw else ""
            rows.append({"count": n, "typeStatusVerbatim": ts, "sex": sex})
        if not rows:
            rows = [{"count": None, "typeStatusVerbatim": "", "sex": ""}]
        for r in rows:
            r["inst"] = "; ".join(dict.fromkeys(insts))
            out.append(r)
    return out, flags

def norm_type(ts):
    if not ts: return ""
    if re.match(r"non-?types?", ts): return ""
    t = ts.replace("co-type","cotype").rstrip("s") if ts.startswith("para") and ts.endswith("s") else ts
    t = re.sub(r"^co-?type$", "syntype", ts) if re.match(r"^co-?types?$", ts) else t
    t = t.rstrip("s") if t.endswith("types") else t
    return t.capitalize()

# ----------------------------------------------------------------- 6. main extraction
LABEL = re.compile(
    r"^(Type\s+Material|Type\s+Specimens|Non-?type\s+Material|Other\s+Examined\s+Material|"
    r"Examined\s+Material|Examined\s+Specimens|Specimens\s+Examined|Material\s+Examined|"
    r"Specimens\s+Studied|Material\s+Studied)\s*[:.—-]?\s*(.*)$",
    re.I,
)
STOP = re.compile(
    r"^(Comments|Etymology|Diagnosis|Description|Figs?|Distribution|Biology|Hosts?|Key|Remarks|"
    r"Notes|Similar|Differs|Discussion|Ecology|Natural History|Taxonomy|Acknowledg(?:e)?ments)\b",
    re.I,
)

def main():
    raw = open(SRC, encoding="utf-8-sig").read()
    txt = clean(raw)
    lines = txt.split("\n")
    metadata = read_front_matter(lines)
    table_rows = parse_occurrence_table(lines)
    paper_ref = metadata.get("publishedin", "")
    paper_refs = metadata.get("associatedreferences", paper_ref)
    paper_prefix = metadata.get("paper_id", "")
    if not table_rows:
        cid_tokens = len(re.findall(r"\(cid:\d+\)", raw, re.I))
        readable_words = len(re.findall(r"\b[A-Za-z]{4,}\b", raw))
        if cid_tokens > 20 and readable_words < cid_tokens:
            raise ValueError(
                f"{SRC} contains mostly unresolved PDF character tokens (cid:...). "
                "Re-export the source as searchable text/Markdown or run OCR before parsing."
            )
    if table_rows is not None:
        if not paper_prefix:
            paper_prefix = re.sub(r"[^A-Za-z0-9]+", "", Path(SRC).stem).upper()[:16] or "OCC"
        for i, row in enumerate(table_rows, 1):
            if not row["occurrenceID"]:
                row["occurrenceID"] = f"{paper_prefix}-{i:04d}"
        write_output(table_rows)
        print(f"occurrence table rows: {len(table_rows)}")
        return

    checklist = load_checklist(lines)
    if checklist:
        sp, ck_end = checklist
    else:
        sp, ck_end = OrderedDict(), 0
    ref_idx = next(
        (i for i, line in enumerate(lines)
         if re.match(r"^\s*References Cited\b", heading_text(line), re.I) and i > ck_end),
        len(lines),
    )

    # species headings
    heads = []  # (line_idx, g, e)
    if checklist:
        for i in range(ck_end, ref_idx):
            l = heading_text(lines[i]).strip()
            m = re.match(r"^([A-Z][a-z]+) ([a-z\-]+)\b(.*)$", l)
            if not m: continue
            g, e, rest = m.groups()
            if (g, e) not in sp: continue
            if ":" in rest or re.search(r",\s?p\.|\bp\. ?\d", rest): continue
            if len(l) > 110: continue
            prev = lines[i-1].strip() if i else ""
            if prev: continue
            if heads and heads[-1][1:] == (g, e): continue
            heads.append((i, g, e))
    else:
        candidates = find_treatment_headings(lines, 0, ref_idx)
        for candidate_index, (i, g, e, rest) in enumerate(candidates):
            next_index = candidates[candidate_index + 1][0] if candidate_index + 1 < len(candidates) else ref_idx
            if any(LABEL.match(heading_text(line).strip()) for line in lines[i + 1:next_index]):
                sp[(g, e)] = rest.strip()
                heads.append((i, g, e))
    if not heads:
        raise ValueError(
            f"No supported occurrence format found in {SRC}. Expected a Markdown occurrence table "
            "with the output columns, or taxonomic treatments with specimen/material sections."
        )
    found = {(g, e) for _, g, e in heads}
    missing = [k for k in sp if k not in found]

    rows = []
    stats = {"blocks": 0}
    is_xyleborini = "Xyleborini of New Guinea" in raw
    if not paper_prefix:
        paper_prefix = "HC2013" if is_xyleborini else (
            re.sub(r"[^A-Za-z0-9]+", "", Path(SRC).stem).upper()[:16] or "OCC"
        )
    if not paper_ref and is_xyleborini:
        paper_ref = PUBLISHED_IN
    if not paper_refs:
        paper_refs = paper_ref
    for hi, (hline, g, e) in enumerate(heads):
        nxt = heads[hi+1][0] if hi+1 < len(heads) else ref_idx
        body = lines[hline:nxt]
        accepted = f"{g} {e}"
        author, from_paper = fmt_author(sp[(g, e)])
        base_flags = set()
        if from_paper: base_flags.add("authorship_from_paper_author_year")
        if not author: base_flags.add("authorship_not_stated")
        # synonym binomials in synonymy lines (before first Diagnosis)
        syn = []
        for l in body[1:40]:
            text = heading_text(l).strip()
            if STOP.match(text): break
            mm = re.match(r"^([A-Z][a-z]+) ([a-z\-]+)\b", text)
            if mm and mm.groups() not in syn: syn.append(mm.groups())
        # material blocks
        j = 0
        sp_rows = []
        while j < len(body):
            m = LABEL.match(heading_text(body[j]).strip())
            if not m:
                j += 1; continue
            label = re.sub(r"\s+", " ", m.group(1)).lower()
            buf = [m.group(2)]
            j += 1
            while j < len(body):
                s = body[j].strip()
                acc0 = " ".join(buf).strip()
                section_text = heading_text(s)
                if re.match(r"^Figs?\b", section_text) and not acc0.endswith((".", ")")):
                    while j < len(body) and body[j].strip(): j += 1      # skip a figure caption that interrupts the block
                    continue
                if STOP.match(section_text) or LABEL.match(section_text): break
                if not s:
                    acc = " ".join(buf).strip()
                    if acc.endswith((".", ")")) : break
                    j += 1; continue
                buf.append(s); j += 1
            block = re.sub(r"\s+", " ", " ".join(buf)).strip()
            block = re.sub(r"(?<=[a-z])- (?=[a-z])", "", block)
            stats["blocks"] += 1
            sp_rows += parse_block(label, block, accepted, syn, sp_rows)
        for r in sp_rows:
            r["scientificNameAuthorship"] = author
            r["_flags"] |= base_flags
            rows.append(r)

    # finish: IDs + CSV
    final = []
    for n, r in enumerate(rows, 1):
        r["occurrenceID"] = f"{paper_prefix}-{n:04d}"
        r["qc_flags"] = "; ".join(sorted(r.pop("_flags")))
        r["basisOfRecord"] = "PreservedSpecimen"
        r["taxonRank"] = "species"
        r["publishedIn"] = paper_ref
        r["associatedReferences"] = paper_refs
        if not paper_ref:
            r["qc_flags"] = "; ".join(filter(None, (r["qc_flags"], "publication_reference_not_provided")))
        final.append({c: r.get(c, "") for c in COLUMNS})
    write_output(final)
    if checklist:
        print(f"species in checklist: {len(sp)}  headings found: {len(found)}  blocks: {stats['blocks']}  rows: {len(final)}")
        print("checklist species without heading:", missing)
    else:
        print(f"taxa identified: {len(sp)}  blocks: {stats['blocks']}  rows: {len(final)}")

# ----------------------------------------------------------------- 7. block parsing
def new_row(accepted, flags):
    return {"scientificName": accepted, "_flags": set(flags)}

def split_taxa(text):
    """split 'A. resecta: ...; X. opacicaudus: ...' into [(prefix or None, text)]"""
    pat = re.compile(r"(?:^|(?<=[.)]\s))((?:[A-Z]\.\s?|[A-Z][a-z]+\s)[a-z\-]+(?:\s[a-z\-]+)?):\s")
    ms = list(pat.finditer(text))
    if not ms: return [(None, text)]
    out = []
    if ms[0].start() > 0 and text[:ms[0].start()].strip():
        out.append((None, text[:ms[0].start()].strip()))
    for k, m in enumerate(ms):
        end = ms[k+1].start() if k+1 < len(ms) else len(text)
        out.append((m.group(1), text[m.end():end].strip()))
    return out

def resolve_taxon(prefix, accepted, syn, flags):
    if not prefix: return accepted
    pm = re.match(r"^([A-Z])[a-z]*\.?\s+([a-z\-]+)", prefix)
    init, epi = pm.groups()
    ag, ae = accepted.split()
    if epi == ae or (len(ae) > 5 and epi[:5] == ae[:5]):
        if init != ag[0]: flags.add(f"examined_under_other_genus:{prefix}")
        return accepted
    for (sg, se) in syn:
        if sg[0] == init and se == epi:
            flags.add(f"specimens_under_synonym:{sg} {se}")
            return accepted
    flags.add(f"specimens_under_other_name:{prefix}")
    return accepted

def parse_block(label, block, accepted, syn, prior_rows):
    if label.startswith(("type material", "type specimens")):
        return parse_type(block, accepted)
    rows = []
    # "30 specimens collected at the same collection event as the type"
    m = re.match(r"^(\d+) specimens? collected at the same", block)
    if m:
        r = new_row(accepted, {"inherits_locality_from_holotype"})
        hol = next((x for x in prior_rows if x.get("typeStatus") == "Holotype"), None)
        if hol:
            for k in ("locality","stateProvince","country","countryID","island","islandGroup","decimalLatitude",
                      "decimalLongitude","verbatimCoordinates","georeferenceRemarks","date","verbatimDate","year",
                      "recordedBy","institutionCode","verbatimLocality"):
                if k in hol: r[k] = hol[k]
        r["individualCount"] = int(m.group(1))
        r["_flags"].add("verbatim_text:" + block[:60])
        return [r]
    for prefix, text in split_taxa(block):
        flags0 = set()
        name = resolve_taxon(prefix, accepted, syn, flags0)
        state = new_state()
        for mm in re.finditer(r"([^()]*)\(([^()]*)\)", text):
            geo = mm.group(1).lstrip(" ,;.").rstrip(" ,;")
            if geo.endswith(".") and not re.search(r"\b\w{1,3}\.$", geo): geo = geo[:-1]
            geo = re.sub(r"^and\s+", "", geo)
            info = mm.group(2)
            flags = set(flags0)
            # a parenthesis without institution/count/type word is a locality note, glue to geo
            if not (INST_RE.search(info) or re.search(r"^\d+\b", info.strip()) or re.search(TYPE_WORDS, info, re.I)):
                continue
            geo_clean = geo
            if geo_clean:
                state = apply_geo(state, geo_clean, flags)
            infos, f2 = parse_info(info)
            flags |= f2
            st = finalize_geo(state, flags)
            for it in infos:
                r = new_row(name, flags)
                r.update({"locality": st["locality"], "stateProvince": st["province"], "country": st["country"],
                          "island": st["island"], "islandGroup": ISLAND_GROUP.get(st["island"], ""),
                          "countryID": COUNTRIES.get(st["country"], ""),
                          "verbatimLocality": (geo_clean + " (" + info + ")").strip(),
                          "institutionCode": it["inst"], "individualCount": it["count"] if it["count"] is not None else "",
                          "typeStatusVerbatim": it["typeStatusVerbatim"], "typeStatus": norm_type(it["typeStatusVerbatim"]),
                          "sex": it["sex"]})
                if it["count"] is None: r["_flags"].add("count_not_stated")
                if not it["inst"]: r["_flags"].add("institution_not_stated")
                if not st["locality"]: r["_flags"].add("locality_not_given")
                rows.append(r)
            if not st["locality"] and not geo_clean: pass
    if not rows:
        r = new_row(accepted, {"block_unparsed"}); r["verbatimLocality"] = block; rows.append(r)
    return rows

def parse_type(block, accepted):
    rows = []
    # split holotype part / paratype part
    m = re.search(r"\b(Paratypes?|Syntypes?|Lectotype|Paralectotypes?|Allotype|Neotype)\b", block)
    hol_txt = block[:m.start()].strip() if m else block
    para_txt = block[m.start():].strip() if m else ""
    hol_row = None
    if hol_txt:
        hol_row = type_part(hol_txt, accepted, None)
        rows.append(hol_row)
    if para_txt:
        rows.append(type_part(para_txt, accepted, hol_row))
    return rows

def type_part(txt, accepted, hol):
    flags = set()
    r = new_row(accepted, flags)
    verbatim = txt
    mt = re.match(r"^(Holotype|Paratypes?|Syntypes?|Lectotype|Paralectotypes?|Allotype|Neotype)\b[:,]?\s*(.*)$", txt, re.S)
    ts, rest = (mt.group(1).lower(), mt.group(2)) if mt else ("", txt)
    r["typeStatusVerbatim"] = ts
    r["typeStatus"] = ts.rstrip("s").capitalize() if ts else ""
    cnt = re.match(r"^\((\d+)\)\s*:?\s*(.*)$", rest, re.S)
    n = 1
    if cnt: n = int(cnt.group(1)); rest = cnt.group(2)
    r["individualCount"] = n
    sx = re.match(r"^(male|female),\s*(.*)$", rest, re.S)
    if sx: r["sex"] = sx.group(1); rest = sx.group(2)
    rest = re.sub(r"^here designated\.\s*", "", rest)
    r["_flags"].add("holotype_designated_here" if "here designated" in txt else "type_data_from_text")
    # institution(s): last parenthesis codes, or trailing "(MSUC, BMNH and NHMW)"
    insts = []
    ms = list(re.finditer(r"\(([^()]*)\)", rest))
    inst_par = None
    for mm in reversed(ms):
        codes = INST_RE.findall(mm.group(1))
        if codes: inst_par = mm; insts = codes; break
    if not insts:
        codes = INST_RE.findall(rest)
        insts = [c for c in codes if c not in COUNTRIES]
    r["institutionCode"] = "; ".join(dict.fromkeys(insts))
    same = re.search(r"same (?:data|collection event|locality)", rest)
    if same and hol is not None:
        for k in ("locality","stateProvince","country","countryID","island","islandGroup","decimalLatitude","decimalLongitude",
                  "verbatimCoordinates","georeferenceRemarks","date","verbatimDate","year","recordedBy","verbatimLocality"):
            if k in hol: r[k] = hol[k]
        r["_flags"].add("paratype_shares_locality_with_holotype")
        r["verbatimLocality"] = hol.get("verbatimLocality", "")
        return r
    geo_txt = rest
    if inst_par:
        geo_txt = rest[:inst_par.start()] + rest[inst_par.end():]
    geo_txt = geo_txt.strip(" .,;")
    # coordinates
    c = parse_coords(geo_txt)
    if c:
        lat, lon, vtxt, span = c
        r.update({"decimalLatitude": lat, "decimalLongitude": lon, "verbatimCoordinates": vtxt,
                  "georeferenceRemarks": "Degrees and decimal minutes converted to decimal degrees; uncertainty not stated in source"})
        r["_flags"].add("coordinates_require_verification")
        geo_txt = (geo_txt[:span[0]] + geo_txt[span[1]:]).replace("()", "")
    # year and collector
    ym = re.search(r"\b(19\d\d|20\d\d)\b", geo_txt)
    if ym:
        r.update({"year": int(ym.group(1)), "date": ym.group(1), "verbatimDate": ym.group(1)})
        before = geo_txt[:ym.start()]
        geo_txt = before + geo_txt[ym.end():]
        parts = [p.strip() for p in before.split(",")]
        coll = parts[-1] if parts else ""
        if re.search(r"[A-Z]\.", coll) or re.search(r"\bcoll\b", coll):
            r["recordedBy"] = re.sub(r"\s*coll\.?", "", coll).replace(" and ", "; ").strip()
            geo_txt = ", ".join(parts[:-1])
        r["_flags"].add("date_year_only")
    # paren notes inside locality
    notes = re.findall(r"\(([^()]*)\)", geo_txt)
    for nt in notes:
        r["_flags"].add("note_in_locality:" + nt.strip())
    geo_txt = re.sub(r"\([^()]*\)", "", geo_txt)
    geo_txt = re.sub(r"[:.]\s+", ", ", geo_txt).strip(" ,.")
    flags2 = set()
    st = apply_geo(new_state(), geo_txt, flags2)
    st = finalize_geo(st, flags2)
    r["_flags"] |= flags2
    r.update({"locality": st["locality"], "stateProvince": st["province"], "country": st["country"],
              "island": st["island"], "islandGroup": ISLAND_GROUP.get(st["island"], ""),
              "countryID": COUNTRIES.get(st["country"], ""), "verbatimLocality": re.sub(r"\s+", " ", verbatim)})
    if not insts: r["_flags"].add("institution_not_stated")
    return r

if __name__ == "__main__":
    main()
