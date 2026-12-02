#!/usr/bin/env python3
"""Parse occurrence data from Pfeiffer et al. 2011, 'The Formicidae of Borneo' (Asian Myrmecology 4: 9-58).

  python parse_pfeiffer.py records  records_pp15-16.txt   out_prefix   # specimen records (pp. 15-16)
  python parse_pfeiffer.py appendix paper.md              out_prefix   # Appendix 1 checklist (pp. 32-58)

Output: <out_prefix>.csv and <out_prefix>.md with the same 29 Darwin Core-like columns used for Hulcr & Cognato 2013."""
import re, sys, csv
from collections import OrderedDict, Counter

COLUMNS = ["occurrenceID","basisOfRecord","scientificName","scientificNameAuthorship","taxonRank","typeStatus",
           "typeStatusVerbatim","sex","individualCount","locality","verbatimLocality","decimalLatitude",
           "decimalLongitude","verbatimCoordinates","coordinateUncertaintyInMeters","georeferenceRemarks","date",
           "verbatimDate","year","recordedBy","island","islandGroup","stateProvince","country","countryID",
           "institutionCode","publishedIn","associatedReferences","qc_flags"]
PUBLISHED_IN = ("Pfeiffer, M., Mezger, D., Hosoishi, S., Bakhtiar, E.Y., & Kohout, R.J. (2011). The Formicidae of Borneo "
                "(Insecta: Hymenoptera): a preliminary species list. Asian Myrmecology, 4, 9-58.")
ROMAN = {"i":1,"ii":2,"iii":3,"iv":4,"v":5,"vi":6,"vii":7,"viii":8,"ix":9,"x":10,"xi":11,"xii":12}

# ------------------------------------------------------------------ shared helpers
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

def write_outputs(rows, prefix):
    out = []
    for r in rows:
        r = dict(r)
        r["qc_flags"] = "; ".join(sorted(r.pop("_flags", set())))
        r["publishedIn"] = PUBLISHED_IN
        out.append({c: r.get(c, "") for c in COLUMNS})
    with open(prefix + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS); w.writeheader(); w.writerows(out)
    with open(prefix + ".md", "w", encoding="utf8") as f:
        f.write("| " + " | ".join(COLUMNS) + " |\n| " + " | ".join(["---"]*len(COLUMNS)) + " |\n")
        for r in out:
            f.write("| " + " | ".join(str(r[c]).replace("|", "/") for c in COLUMNS) + " |\n")
    return out

# ================================================================== A. specimen records (pp. 15-16)
STATES = {  # upper-case token in the source -> (island, country, countryID, stateProvince)
    "BORNEO": ("Borneo", None, None, None),
    "BRUNEI": (None, "Brunei", "BN", ""),
    "SABAH": (None, "Malaysia", "MY", "Sabah"),
    "SARAWAK": (None, "Malaysia", "MY", "Sarawak"),
    "KALIMANTAN TIMUR": (None, "Indonesia", "ID", "Kalimantan Timur"),
}
DATE_PATTERNS = [
    ("range",  re.compile(r"(\d{1,2})\.([ivx]+)[–-](\d{1,2})\.([ivx]+)\.(\d{3,4})")),   # 20.viii–10.ix.1982
    ("dd-dd",  re.compile(r"(\d{1,2})[–-](\d{1,2})\.([ivx]+)\.(\d{3,4})")),             # 22–26.vi.1994
    ("dmy",    re.compile(r"(\d{1,2})\.([ivx]+)\.(\d{3,4})")),                          # 6.ii.1972
    ("my",     re.compile(r"\b([ivx]+)\.(\d{4})\b")),                                   # ix.1996
    ("y",      re.compile(r"(?<![\d.])(1[89]\d\d|20\d\d)(?![\d.])")),                   # 1993
]
def fix_year(y, flags):
    if len(y) == 3:
        flags.add(f"year_typo_{y}_assumed_1{y}"); return "1" + y
    return y

def find_date(s, flags):
    """returns (iso, verbatim, year, start, end) or None"""
    for kind, rx in DATE_PATTERNS:
        m = rx.search(s)
        if not m: continue
        g = m.groups()
        try:
            if kind == "range":
                d1, m1, d2, m2, y = g; y = fix_year(y, flags)
                iso = f"{y}-{ROMAN[m1]:02d}-{int(d1):02d}/{y}-{ROMAN[m2]:02d}-{int(d2):02d}"
            elif kind == "dd-dd":
                d1, d2, mo, y = g; y = fix_year(y, flags)
                iso = f"{y}-{ROMAN[mo]:02d}-{int(d1):02d}/{y}-{ROMAN[mo]:02d}-{int(d2):02d}"
            elif kind == "dmy":
                d, mo, y = g; y = fix_year(y, flags)
                iso = f"{y}-{ROMAN[mo]:02d}-{int(d):02d}"
            elif kind == "my":
                mo, y = g; iso = f"{y}-{ROMAN[mo]:02d}"; flags.add("date_month_only")
            else:
                y = g[0]; iso = y; flags.add("date_year_only")
        except KeyError:
            continue
        return iso, m.group(0), iso[:4], m.start(), m.end()
    return None

PERSON = re.compile(r"^(?:[A-Z]\.){1,3}\s?[A-Z][\w\-ü]+(?: [A-Z][\w]+)?$|^[A-Z][a-z]+ [A-Z][a-z]+$|^[A-Z][a-z]+$")
CASTE = re.compile(r"\b(workers? and males|winged queen|workers?|males?|queens?|gynes?)\b")
FIELD_CODE = re.compile(r"\b[A-Z]{2}\d{2}-[A-Z]{3}-\d+\b")

def parse_record_header(h):
    h = h.strip()
    m = re.match(r"^([A-Z][a-z]+)(?:\s+\(([A-Z][a-z]+)\))?\s+([a-z\-]+)(?:\s+(?:subsp\.\s+)?([a-z\-]+))?\s+([A-Z].+?),?\s+(\d{4})$", h)
    g, sub, ep, ssp, auth, yr = m.groups()
    name = f"{g} {ep}" + (f" {ssp}" if ssp else "")
    return name, ("subspecies" if ssp else "species"), f"{auth.strip()}, {yr}", sub

def parse_records(path, prefix):
    txt = open(path, encoding="utf8").read()
    blocks = re.split(r"^## ", txt, flags=re.M)[1:]
    rows = []
    n = 0
    for b in blocks:
        head, _, body = b.partition("\n")
        name, rank, author, subgenus = parse_record_header(head)
        body = " ".join(l.strip() for l in body.strip().split("\n") if l.strip() and not l.startswith("#"))
        base_flags = {"manually_reordered_from_two_column_layout"} | ({f"subgenus:{subgenus}"} if subgenus else set())
        if "New record for Borneo" in body: base_flags.add("new_record_for_Borneo")
        m = re.match(r"^Collection data:\s*(.*)$", body)
        data = m.group(1)
        # split off determiner and trailing remarks
        dm = re.search(r";\s*det\.\s*(.+?)\.\s*((?:New record|Worldwide).*)$", data)
        ident = ""
        if dm:
            ident = dm.group(1).strip(); data = data[:dm.start()]
            if "tramp" in dm.group(2): base_flags.add("remark:worldwide_distributed_tramp_species")
        if ident: base_flags.add(f"identifiedBy:{ident}")
        state = {"island": "", "country": "", "countryID": "", "stateProvince": ""}
        prev_loc = ""
        for seg in [s.strip() for s in data.split(";") if s.strip()]:
            n += 1
            flags = set(base_flags)
            verbatim = seg
            rest = seg
            inherits_locality = False
            if rest.lower().startswith("ditto"):
                rest = rest[5:].lstrip(", "); inherits_locality = True
                flags.add("locality_inherited_from_ditto")
            # leading UPPER-CASE tokens (island/country/state)
            um = re.match(r"^((?:[A-Z]{3,}(?: [A-Z]{3,})?[,:]\s*)+)", rest)
            if um:
                for tok in re.split(r"[,:]\s*", um.group(1)):
                    tok = tok.strip()
                    if not tok: continue
                    isl, ctry, cid, sp = STATES[tok]
                    if isl: state["island"] = isl
                    if ctry:
                        if ctry != state["country"]: state["stateProvince"] = ""
                        state.update(country=ctry, countryID=cid)
                    if sp is not None and ctry: state["stateProvince"] = sp
                rest = rest[um.end():]
            # coordinates
            lat = lon = vcoord = ""
            c = parse_coords(rest)
            if c:
                lat, lon, vcoord, span = c
                rest = (rest[:span[0]] + rest[span[1]:]).replace(" ,", ",")
                rest = re.sub(r",\s*,", ",", rest).strip(" ,")
                flags.add("coordinates_require_verification")
            # field code
            fc = FIELD_CODE.search(rest)
            if fc:
                flags.add(f"field_code:{fc.group(0)}"); rest = FIELD_CODE.sub("", rest).replace("  ", " ")
            # date
            dt = find_date(rest, flags)
            before, after = rest, ""
            iso = vdate = year = ""
            if dt:
                iso, vdate, year, s0, e0 = dt
                before, after = rest[:s0], rest[e0:]
            else:
                flags.add("date_not_given")
            tokens_b = [t.strip() for t in re.split(r",\s*", before.strip(" ,")) if t.strip()]
            tokens_a = [t.strip() for t in re.split(r",\s*", after.strip(" ,")) if t.strip()]
            if not dt:   # no date: tokens after locality are caste / collector at the end
                tokens_a = []
                if tokens_b and PERSON.match(tokens_b[-1]) and len(tokens_b) > 1:
                    tokens_a = [tokens_b.pop()]
            # merge digit-only tokens (e.g. "14/6", "57") into previous
            merged = []
            for t in tokens_a:
                if re.match(r"^[\d/.]+$", t) and merged: merged[-1] += ", " + t
                else: merged.append(t)
            collector = ""; inst = ""; count = ""
            for t in merged:
                if t.startswith("fog."): flags.add("method:fogging " + t[4:].strip())
                elif t.endswith(" coll."):
                    inst = t[:-6].strip(); flags.add("USM_coll_interpreted_as_institution_not_collector")
                elif not collector:
                    am = re.match(r"^(.*?)\s+accs?\.?\s*(.*)$", t)
                    if am: collector = am.group(1); flags.add(f"accession:{am.group(2)}")
                    else: collector = t
            # caste tokens inside locality tokens
            loc_tokens = []
            for t in tokens_b:
                cm = CASTE.search(t)
                if cm and len(t) == len(cm.group(0)):
                    flags.add(f"caste:{cm.group(0)}")
                    if cm.group(0) in ("worker", "winged queen"): count = 1; flags.add("count_inferred_from_singular")
                else: loc_tokens.append(t)
            locality = ", ".join(loc_tokens)
            if inherits_locality and not locality: locality = prev_loc
            elif not locality: flags.add("locality_missing")
            prev_loc = locality
            if collector and not PERSON.match(collector): flags.add("collector_format_unusual")
            n_flag = ("date_verbatim:" + vdate) if vdate else ""
            if n_flag: flags.add(n_flag)
            row = {"occurrenceID": f"PF2011-R{n:03d}", "basisOfRecord": "PreservedSpecimen", "scientificName": name,
                   "scientificNameAuthorship": author, "taxonRank": rank, "individualCount": count,
                   "locality": locality, "verbatimLocality": verbatim, "decimalLatitude": lat, "decimalLongitude": lon,
                   "verbatimCoordinates": vcoord, "date": iso, "verbatimDate": vdate, "year": year,
                   "recordedBy": collector, "island": state["island"], "islandGroup": "Greater Sunda Islands",
                   "stateProvince": state["stateProvince"], "country": state["country"], "countryID": state["countryID"],
                   "institutionCode": inst, "associatedReferences": PUBLISHED_IN, "_flags": flags}
            if vcoord:
                row["georeferenceRemarks"] = "Degrees-minutes(-seconds) converted to decimal degrees; uncertainty not stated in source"
            rows.append(row)
    out = write_outputs(rows, prefix)
    print(f"records: {len(out)} rows from {len(blocks)} taxa")

# ================================================================== B. Appendix 1 checklist (pp. 32-58)
SUBFAMILIES = {"Aenictinae","Amblyoponinae","Cerapachyinae","Dolichoderinae","Dorylinae","Ectatommatinae","Formicinae",
               "Leptanillinae","Myrmicinae","Ponerinae","Proceratiinae","Pseudomyrmecinae"}
TABLE1 = {"Myrmicinae":(42,315,17),"Formicinae":(19,213,21),"Ponerinae":(14,59,10),"Dolichoderinae":(6,49,4),
          "Ectatommatinae":(2,22,0),"Pseudomyrmecinae":(1,16,0),"Aenictinae":(1,14,0),"Proceratiinae":(3,12,0),
          "Cerapachyinae":(1,10,0),"Amblyoponinae":(4,3,0),"Leptanillinae":(1,2,0),"Dorylinae":(3,2,0)}  # genera, species, subspecies
YEAR = r"(?:1[6-9]\d\d|20\d\d)"
GENUS_RE = r"[A-Z][a-z]+"
START_RE = re.compile(rf"^{GENUS_RE} (?:[a-z\-]+ )?(?:[a-z\-]+ )?[A-Z(]")
ENTRY_PAREN = re.compile(rf"^(?P<genus>{GENUS_RE})(?:\s+(?P<ep>[a-z\-]+))?(?:\s+(?P<ssp>[a-z\-]+))?\s+(?P<auth>\([^()]*?(?P<year>{YEAR})\))(?P<rest>(?:\s.*)?)$")
ENTRY_PLAIN = re.compile(rf"^(?P<genus>{GENUS_RE})(?:\s+(?P<ep>[a-z\-]+))?(?:\s+(?P<ssp>[a-z\-]+))?\s+(?P<auth>[A-Z][^()]*?),?\s*(?P<year>{YEAR})(?P<rest>(?:\s.*)?)$")
ENTRY_SPNOV = re.compile(rf"^(?P<genus>{GENUS_RE})\s+(?P<ep>[a-z\-]+)\s+(?P<auth>[A-Z][\w\-]+) sp\. nov\.(?P<rest>(?:\s.*)?)$")
LEADING = re.compile(r"^(\d|\(added|revived|Unresolved|Raised)")
NOISE = [re.compile(p) for p in (r"^\d+ - The Formicidae of Borneo\.indd", r"^\d* ?Martin Pfeiffer, Dirk Mezger",
         r"^The Formicidae of Borneo \(Insecta: Hymenoptera\)( \d+)?$", r"^Appendix 1 \(continued\)", r"^Species and subspecies Type",
         r"^(\. ){3,}\.?$", r"^ASIAN MYRMECOLOGY", r"^A Journal of the International Network", r"^\|")]

def appendix_lines(path):
    lines = open(path, encoding="utf8").read().replace("\f", "\n").split("\n")
    start = next(i for i, l in enumerate(lines) if l.strip().startswith("Appendix 1. List of species"))
    # skip the legend paragraph: real data starts after the first column header line
    first = next(i for i in range(start, len(lines)) if lines[i].strip().startswith("Species and subspecies Type"))
    out = []
    for l in lines[first:]:
        s = re.sub(r"[\uf000-\uf8ff\u00a0]", " ", l).strip()     # private-use glyphs = lost antweb/antbase icons
        s = re.sub(r"\s+", " ", s)
        if not s or any(p.search(s) for p in NOISE): continue
        out.append(s)
    return out

def has_year(s): return bool(re.search(YEAR, s)) or "sp. nov." in s
def is_entry_start(s):
    return bool(START_RE.match(s)) and (has_year(s) or s.endswith(",") or s.endswith("&"))

def logical_entries(lines):
    """-> list of dicts {sub, text, pre:[], post:[]}"""
    items = []          # ("sub", name) | ("entry", text) | ("orphan", text)
    i = 0
    while i < len(lines):
        s = lines[i]
        if " " not in s and s.capitalize() in SUBFAMILIES:
            items.append(("sub", s.capitalize())); i += 1; continue
        if is_entry_start(s):
            if not has_year(s):          # wrapped author / year on a later line
                mids, k = [], None
                for j in range(i + 1, min(i + 4, len(lines))):
                    if re.search(YEAR, lines[j]) and re.match(r"^(?:[A-Z][\w\-]+,? ?)*" + YEAR + "$", lines[j]):
                        k = j; break
                    mids.append(lines[j])
                if k is not None:
                    s = f"{s} {lines[k]} {' '.join(mids)}".strip(); i = k + 1
                    items.append(("entry", s)); continue
            items.append(("entry", s)); i += 1; continue
        items.append(("orphan", s)); i += 1
    entries, cur_sub, last, pending = [], "", None, []
    for kind, v in items:
        if kind == "sub": cur_sub = v; continue
        if kind == "orphan":
            if LEADING.match(v): pending.append(v)
            elif last is not None: last["post"].append(v)
            continue
        e = {"sub": cur_sub, "text": v, "pre": pending, "post": []}
        pending = []; entries.append(e); last = e
    return entries

def parse_rest(rest):
    flags = set(); tmark = ""; codes = []; refs = []
    rest = rest.strip()
    m = re.match(r"^(\(X\)|X)(?=\s|,|$)", rest)
    if m: tmark = m.group(1); rest = rest[m.end():]
    rest = rest.lstrip(" ,")
    while True:
        m = re.match(r"^(?:(A|B)\b|(\d+[a-z]?)\b)\s*,?\s*", rest)
        if not m: break
        if m.group(1): codes.append(m.group(1))
        else: refs.append(m.group(2))
        rest = rest[m.end():]
    return tmark, codes, refs, rest.strip(" ,")

def parse_appendix(path, prefix):
    entries = logical_entries(appendix_lines(path))
    rows, stats, n = [], OrderedDict(), 0
    for e in entries:
        n += 1
        flags = {"appendix1_checklist_record_no_specimen_data"}
        t = e["text"]
        mp = ENTRY_PAREN.match(t) or ENTRY_PLAIN.match(t)
        if mp:
            g = mp.groupdict(); auth = g["auth"] if g["auth"].startswith("(") else f"{g['auth'].strip()}, {g['year']}"
        else:
            ms = ENTRY_SPNOV.match(t)
            if not ms:
                rows.append({"occurrenceID": f"PF2011-A{n:04d}", "scientificName": t, "_flags": {"entry_unparsed"}})
                continue
            g = ms.groupdict(); g["ssp"] = None; auth = g["auth"]; flags.add("sp_nov_in_same_issue_no_year_given")
        auth = auth.replace(" and ", " & ")
        auth = re.sub(r"(& [A-Z][\w\-]+) (\d{4})$", r"\1, \2", auth)
        auth = re.sub(r"^([A-Z][\w\- ]+(?:, [A-Z][\w\- ]+)* ?&? ?[A-Z][\w\-]+) (\d{4})$", r"\1, \2", auth)
        genus, ep, ssp = g["genus"], g["ep"], g["ssp"]
        rank = "genus" if not ep else ("subspecies" if ssp else "species")
        name = " ".join(x for x in (genus, ep, ssp) if x)
        tmark, codes, refs, remark = parse_rest(g["rest"] or "")
        extra = " ".join(e["pre"] + e["post"]).strip()
        if extra:
            # leading lines carry codes/refs ("40, doubtful, ..."), trailing lines continue the remark
            pre_txt = " ".join(e["pre"])
            if pre_txt:
                _, c2, r2, rm2 = parse_rest(pre_txt); codes += c2; refs += r2; remark = " ".join(x for x in (rm2, remark) if x)
            if e["post"]: remark = " ".join(x for x in (remark, " ".join(e["post"])) if x)
        remark = re.sub(r"\s+", " ", remark).strip(" ,")
        if remark: flags.add("remark:" + remark)
        if re.search(r"doubtful", remark): flags.add("doubtful_record")
        if re.search(r"new record", remark, re.I): flags.add("new_record_for_Borneo")
        if "antbase.org" in remark: flags.add("listed_for_Borneo_by_antbase_org_only")
        am = re.search(r"added (\d+)\. (\d+)\. (\d{4})", remark)
        if am: flags.add(f"added_to_list_{am.group(3)}-{int(am.group(2)):02d}-{int(am.group(1)):02d}")
        tstat = {"X": "Holotype", "(X)": "Type"}.get(tmark, "")
        if tmark: flags.add("type_marker_may_refer_to_types_of_junior_synonyms")
        inst = "; ".join({"A": "ABNC", "B": "BMNH"}[c] for c in dict.fromkeys(codes))
        if "B" in codes: flags.add("code_B_printed_as_BNHM_in_legend")
        refs_txt = "; ".join(f"[{r}]" for r in refs)
        if refs: flags.add("references_numbers_not_resolved_to_citations")
        row = {"occurrenceID": f"PF2011-A{n:04d}", "basisOfRecord": "MaterialCitation", "scientificName": name,
               "scientificNameAuthorship": auth, "taxonRank": rank, "typeStatus": tstat, "typeStatusVerbatim": tmark,
               "locality": "Borneo", "verbatimLocality": t, "island": "Borneo", "islandGroup": "Greater Sunda Islands",
               "institutionCode": inst, "associatedReferences": (f"Reference numbers in Pfeiffer et al. 2011: {refs_txt}" if refs else ""),
               "_flags": flags, "_sub": e["sub"]}
        rows.append(row)
        st = stats.setdefault(e["sub"], {"genera": set(), "species": 0, "subspecies": 0, "genus_only": 0})
        st["genera"].add(genus)
        if rank == "species": st["species"] += 1
        elif rank == "subspecies": st["subspecies"] += 1
        else: st["genus_only"] += 1
    for r in rows: r.pop("_sub", None)
    out = write_outputs(rows, prefix)
    print(f"appendix: {len(out)} entries ({sum(r['taxonRank']=='species' for r in out)} species, "
          f"{sum(r['taxonRank']=='subspecies' for r in out)} subspecies, {sum(r['taxonRank']=='genus' for r in out)} genus-only)")
    print(f"{'subfamily':18} genera(parsed/Table1)  species(parsed/Table1)  subspecies(parsed/Table1)")
    for sf, st in stats.items():
        t1 = TABLE1.get(sf, ("?", "?", "?"))
        print(f"{sf:18} {len(st['genera']):>6}/{t1[0]:<14} {st['species']:>6}/{t1[1]:<14} {st['subspecies']:>6}/{t1[2]}")
    unparsed = [r for r in out if "entry_unparsed" in r["qc_flags"]]
    print("unparsed entries:", len(unparsed)); [print("  ", r["scientificName"]) for r in unparsed[:15]]

if __name__ == "__main__":
    mode, src, prefix = sys.argv[1:4]
    {"records": parse_records, "appendix": parse_appendix}[mode](src, prefix)
