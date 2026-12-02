#!/usr/bin/env python3
"""Parse MATERIAL paragraphs of Proszynski & Deeleman-Reinhold (Arthropoda Selecta 19(3): 153-188) into the 29-column table.
   python parse_proszynski.py paper.md out_prefix
OCR notes: male sign is read as 'Ơ', female sign as 'Q'; the text has one physical line per Markdown paragraph."""
import re, sys, csv

COLUMNS = ["occurrenceID","basisOfRecord","scientificName","scientificNameAuthorship","taxonRank","typeStatus",
           "typeStatusVerbatim","sex","individualCount","locality","verbatimLocality","decimalLatitude",
           "decimalLongitude","verbatimCoordinates","coordinateUncertaintyInMeters","georeferenceRemarks","date",
           "verbatimDate","year","recordedBy","island","islandGroup","stateProvince","country","countryID",
           "institutionCode","publishedIn","associatedReferences","qc_flags"]
PUB = ("Prószyński, J. & Deeleman-Reinhold, C.L. (2010). Description of some Salticidae (Araneae) from the Malay Archipelago. "
       "I. Salticidae of the Lesser Sunda Islands, with comments on related species. Arthropoda Selecta, 19(3): 153-188.")
NEW_SP_AUTHOR = "Prószyński & Deeleman-Reinhold, 2010"
MALE, FEMALE = "[ƠƟ♂]", "[Q♀]"
INST = r"(BMNH|CDML|MCSN|MiIZ|MIIZ|MNHN|NHMW|NHRM|ZMB|MCZ)"
LABELS = r"(?:COMPARATIVE (?:MATERIAL|SPECIMENS?)|MATERIAL|ETYMOLOGY|DIAGNOSIS|DESCRIPTION|REMARKS?|DISTRIBUTION|COMMENTS?|NOTES?|RELATIONSHIPS?|TYPE LOCALITY)[.:]"
ISLAND_COUNTRY = {"Sumbawa":"Indonesia","Lombok":"Indonesia","Bali":"Indonesia","Flores":"Indonesia","Sumba":"Indonesia",
                  "Java":"Indonesia","Sumatra":"Indonesia","Ambon":"Indonesia","Palawan":"Philippines","Borneo":None}
LESSER_SUNDA = {"Sumbawa","Lombok","Bali","Flores","Sumba"}
COUNTRY_ID = {"Indonesia":"ID","Philippines":"PH","Malaysia":"MY","Burma":"MM","Singapore":"SG"}
HABITAT = re.compile(r"^(?:primary |secondary |sec\. |evergreen )?(?:rain)?forest(?:,? .*)?$|^sec\. forest$|^cocos grove$|^from (?:leaves|foliage)$|^l\. litter$|^litter$|^at night$|^night collecting$|^behind cabin$|^secondary forest$|^primary forest$|^primary rainforest$|^rainforest$", re.I)
ELEV = re.compile(r"^\d+(?:[–-]\d+)?\s*m(?:\.?\s?a\.?\s?s\.?)?\.?$")

TYPE_WORDS = r"holotype|allotype|paratypes?|lectotype|paralectotype|syntypes?|type"
ITEM_CTX = re.compile(rf"\s*[—–-]*\s*(?P<ctx>paratypes?|syntypes?)\s*(?P<n>\d+)?\s*(?P<sex>{MALE}{{1,3}}|{FEMALE}{{1,3}}|imm\w*\.?)?\s*,?")
ITEM = re.compile(rf"""\s*(?P<n>\d+)?\s*(?P<sex>{MALE}{{1,3}}|{FEMALE}{{1,3}}|{MALE}{FEMALE}|imm(?:atures?)?\.?)
                      (?=[\s,\[(—-])\s*(?P<par>[\[(][^\])]*[\])])?\s*(?P<typ>{TYPE_WORDS})?\b\s*(?P<par2>[\[(][^\])]*[\])])?\s*,?""", re.X)

def clean_text(s):
    s = re.sub(r"\[([^\]]*)\]\(([^)]*)\)", r"\1", s)            # markdown links
    s = re.sub(r"\(?\[?(?:see )?https?:?\s?//\S+(?:\s*img\.php)?(?:\s*\?id=\d+)?\]?\)?", " ", s)   # photo URLs
    s = re.sub(r"\s\?id=\d+\.?", " ", s)
    s = s.replace("*,*", ", ")
    s = re.sub(r"\*[^*]+\*", "", s)                              # italic species names inside labels
    s = s.replace("*", "")
    s = re.sub(r"[“”\"]", "", s)
    s = re.sub(r"(?<=[a-z])- ?(?=[a-z])", "", s)                # de-hyphenate (Gu-nung -> Gunung)
    s = re.sub(r"(\d)\.\s+(\d{2}\.\d{4})", r"\1.\2", s)         # '19–31. 01.1990'
    return re.sub(r"\s+", " ", s).strip()

def find_date(s):
    for rx, kind in ((r"(\d{1,2})[–-](\d{1,2})\.(\d{1,2})\.(\d{4})", "r"), (r"(\d{1,2})\.(\d{1,2})\.(\d{4})", "d")):
        m = re.search(rx, s)
        if m:
            g = m.groups()
            if kind == "r":
                d1, d2, mo, y = g; iso = f"{y}-{int(mo):02d}-{int(d1):02d}/{y}-{int(mo):02d}-{int(d2):02d}"
            else:
                d, mo, y = g; iso = f"{y}-{int(mo):02d}-{int(d):02d}"
            return iso, m.group(0), y, m.span()
    return None

def parse_items(text, flags):
    pos, items, default_type = 0, [], None
    while pos < len(text):
        m = ITEM_CTX.match(text, pos)
        if m and m.group("ctx"):
            default_type = m.group("ctx").lower()
            if m.group("sex"):
                items.append((m.group("n"), m.group("sex"), default_type, None)); 
            pos = m.end(); continue
        m = ITEM.match(text, pos)
        if not m or m.end() == pos: break
        typ = (m.group("typ") or default_type)
        par = " ".join(x for x in (m.group("par"), m.group("par2")) if x)
        items.append((m.group("n"), m.group("sex"), typ.lower() if typ else None, par or None))
        pos = m.end()
    return items, text[pos:].strip(" ,;—–-")

def expand(items):
    out = []
    for n, sx, typ, par in items:
        if sx.lower().startswith("imm"):
            out.append((int(n) if n else 1, "", typ, par, True)); continue
        if n and len(set(sx)) == 1:
            out.append((int(n), "male" if re.match(MALE, sx[0]) else "female", typ, par, False))
        else:
            for ch in sx:
                out.append((int(n) if (n and len(sx) == 1) else 1, "male" if re.match(MALE, ch) else "female", typ, par, False))
    return out

def parse_geo(geo, flags):
    toks = [t.strip(" .") for t in re.split(r"[:,]\s*", geo) if t.strip(" .")]
    g = {"country": "", "island": "", "stateProvince": "", "islandGroup": "", "locality": []}
    for t in toks:
        if t in COUNTRY_ID: g["country"] = t
        elif t == "Lesser Sunda Islands": g["islandGroup"] = t
        elif re.match(r"^(?:E|East|W|West|N|S) Java$", t):
            g["island"] = "Java"; g["stateProvince"] = re.sub(r"^E ", "East ", re.sub(r"^W ", "West ", t)).replace(" Java", " Java")
        elif re.sub(r"^(?:W|E|N|S) ", "", t) in ISLAND_COUNTRY:
            g["island"] = re.sub(r"^(?:W|E|N|S) ", "", t)
            if re.match(r"^(?:W|E|N|S) ", t): flags.add(f"compass_prefix_in_source:{t}")
        elif t in ("Sabah", "Sarawak"): g["stateProvince"] = t
        elif ELEV.match(t): flags.add("elevation:" + t.replace(" ", ""))
        elif HABITAT.match(t): flags.add("habitat:" + t)
        else: g["locality"].append(t)
    loc = ", ".join(g["locality"])
    if not g["island"]:
        for isl in ISLAND_COUNTRY:
            if isl in loc: g["island"] = isl; flags.add("island_inferred_from_locality_text"); break
    if g["stateProvince"] in ("Sabah", "Sarawak") and not g["country"]:
        g["country"] = "Malaysia"; flags.add("country_inferred_from_state")
    if g["island"] and not g["country"]:
        c = ISLAND_COUNTRY.get(g["island"])
        if c: g["country"] = c; flags.add("country_inferred_from_island")
    if g["island"] in LESSER_SUNDA and not g["islandGroup"]:
        g["islandGroup"] = "Lesser Sunda Islands"; flags.add("islandGroup_from_paper_title")
    if not g["island"] and not g["country"]: flags.add("geography_unrecognized_manual_review")
    g["locality"] = loc
    return g

def parse_material(text, base_flags):
    """one text chunk -> list of rows"""
    flags = set(base_flags)
    verbatim = re.sub(r"\s+", " ", text)
    t = clean_text(text)
    t = re.split(r"\s(?=REMARK\.|DISTRIBUTION\.|ETYMOLOGY\.|COMPARATIVE (?:MATERIAL|SPECIMENS?))", t)[0]
    insts = re.findall(rf"\b{INST}\b", t)
    photo = bool(re.search(r"photograph", t, re.I)) and not insts      # photographed specimens kept in a collection stay specimens
    inst = insts[-1] if insts else ""
    inst = "MiIZ" if inst == "MIIZ" else inst
    if inst: t = re.sub(rf"\s*[—–-]?\s*(?:Coll\. Thorell, )?\b{INST}\b(?: Harvard)?\.?", " ", t).strip()
    extra = re.split(r"\s(?=An additional specimen)", t)
    t = extra[0]
    if len(extra) > 1: flags.add("additional_specimen_mentioned_not_parsed")
    other = None
    om = re.search(r"Other material:\s*(.*)$", t)
    if om: other = om.group(1); t = t[:om.start()].strip()
    pieces = re.split(rf";\s*(?=(?:\d+\s+)?{MALE}|(?:\d+\s+)?{FEMALE})", t)
    rows, base0 = [], None
    for piece in pieces:
        pf = set(flags)
        if photo: pf.add("photograph_record_no_specimen_collected")
        items, rest = parse_items(piece, pf)
        rest = re.sub(r"^(?:from\s+)?", "", re.sub(r"^(?:sp\.?\s+)+", "", rest))
        # label / remark clean-up
        rest = re.split(r"\s*(?:Photographs?\b|Set of photographs|All \d+ photographs|Specimen was not)", rest)[0]
        tm = re.search(r"\b[A-Z][a-z]+\.\s+TYPE\.", rest)
        typ_label = bool(tm)
        if tm: rest = rest.replace(tm.group(0), " ").strip()
        wm = re.search(r"\s*Workman No.*$", rest)
        if wm: pf.add("remark:" + wm.group(0).strip(" ,.")); rest = rest[:wm.start()]
        for b in re.findall(r"\[=[^\]]*\]", rest): pf.add("note:" + b.strip("[]")); 
        rest = re.sub(r"\[=[^\]]*\]", "", rest)
        for b in re.findall(r"\(([^()]*)\)", rest): pf.add("note:" + b.strip())
        rest = re.sub(r"\([^()]*\)", "", rest)
        lm = re.match(r"^\d{4,6}\s+\.?\[[a-z]+\]\s+(?:[A-Z]\.\s?)+", rest)
        if lm: rest = rest[lm.end():]; pf.add("label_text_cleaned")
        det = re.search(r"\bDet\.\s*(.*?)\.?\s*$", rest)
        if det: pf.add(f"identifiedBy:{det.group(1).strip(' .')}"); rest = rest[:det.start()].strip()
        collector = ""
        leg = re.search(r"\bLeg\.\s*(.*)$", rest)
        if leg:
            collector = re.sub(r"\s*&\s*", " & ", leg.group(1)).strip(" .,"); rest = rest[:leg.start()].strip(" ,.")
        em = re.search(r"\.?\s*([A-Z][\w ]+ Exp)\.?\s*$", rest)
        if em and not collector:
            collector = em.group(1) + "."; rest = rest[:em.start()]; pf.add("collector_is_expedition")
        dt = find_date(rest)
        iso = vdate = year = ""
        if dt:
            iso, vdate, year, sp = dt; rest = (rest[:sp[0]] + rest[sp[1]:]).strip(" ,.")
            pf.add("date_verbatim:" + vdate)
        else: pf.add("date_not_given")
        geo = parse_geo(rest, pf)
        base = {"locality": geo["locality"], "verbatimLocality": verbatim, "date": iso, "verbatimDate": vdate, "year": year,
                "recordedBy": collector, "island": geo["island"], "islandGroup": geo["islandGroup"],
                "stateProvince": geo["stateProvince"], "country": geo["country"],
                "countryID": COUNTRY_ID.get(geo["country"], ""), "institutionCode": inst,
                "basisOfRecord": "HumanObservation" if photo else "PreservedSpecimen"}
        if base0 is None: base0, flags0 = base, pf
        for n, sex, typ, par, imm in expand(items):
            r = dict(base); r["_flags"] = set(pf)
            r["individualCount"] = n; r["sex"] = sex
            if sex: r["_flags"].add("sex_from_OCR_symbols")
            if imm: r["_flags"].add("immature_specimens")
            if not typ and typ_label: typ = "type"; r["_flags"].add("type_designation_from_label_text")
            if typ:
                tv = typ.lower(); r["typeStatusVerbatim"] = tv
                r["typeStatus"] = {"paratypes": "Paratype", "syntypes": "Syntype"}.get(tv, tv.capitalize())
            if par: r["_flags"].add("note:" + par.strip("[]()"))
            if "[?]" in (par or ""): r["_flags"].add("type_status_uncertain")
            rows.append(r)
        if not items:
            r = dict(base); r["_flags"] = set(pf) | {"no_specimen_items_parsed_manual_review"}; rows.append(r)
    if other and base0:
        oitems, _ = parse_items(clean_text(other).replace(inst, "").strip(), flags)
        for n, sex, typ, par, imm in expand(oitems):
            r = dict(base0); r["_flags"] = set(flags0) | {"other_material_same_data_as_types"}
            r["individualCount"] = n; r["sex"] = sex
            if imm: r["_flags"].add("immature_specimens")
            if sex: r["_flags"].add("sex_from_OCR_symbols")
            rows.append(r)
    return rows

# ---------------------------------------------------------------- document walk
def parse_heading(plain):
    plain = re.sub(r"\[\?\]\s*", "", plain).strip()
    m = re.match(r"^([A-Z][a-z]+) ([a-zŻż\-]+)\s*(.*)$", plain)
    if not m: return None
    g, ep, rest = m.groups()
    if ":" in rest or len(plain) > 120: return None
    if rest.startswith("sp.n."): return f"{g} {ep}", "species", NEW_SP_AUTHOR, {"authorship_from_paper_author_year", "new_species_in_this_paper"}
    am = re.match(r"^(\(?[A-Z][\w\.&' ,\-]+,? ?\d{4}[a-z]?\)?)\s*(comb\.? ?n\.?|comb\. reinstated)?", rest)
    if am:
        fl = {"combination:" + am.group(2)} if am.group(2) else set()
        return f"{g} {ep}", "species", am.group(1).strip().replace(" and ", " & "), fl
    return None

def main(path, prefix):
    L = open(path, encoding="utf8").read().replace("\r", "").split("\n")
    cur = None; rows = []; nblocks = 0; ncomp = 0
    for i, line in enumerate(L):
        s = line.strip()
        if s.startswith("*") and not s.startswith("**"):
            h = parse_heading(s.replace("*", ""))
            if h: cur = h
            elif re.match(r"^\*[A-Z][a-z]+\* sp\. from ", s): cur = (re.match(r"^\*([A-Z][a-z]+)\*", s).group(1) + " sp.", "genus", "", {"identified_to_genus_only"})
        for mm in re.finditer(r"(?:^|\s)(COMPARATIVE (?:MATERIAL|SPECIMENS?)|MATERIAL)[.:]\s", s):
            if mm.group(1).startswith("COMPARATIVE"): ncomp += 1; continue
            parts = [s[mm.end():]]
            j = i + 1
            while j < len(L):
                u = L[j].strip()
                if u and (re.match(LABELS, u) or re.match(r"^(\*[A-Z]|Figs|!\[|#)", u)): break
                if u: parts.append(u)
                j += 1
            # cut inside the last part at the next label
            joined = " ".join(parts); cut = re.search(LABELS, joined)
            if cut:
                # drop parts after the cut position
                acc, keep = 0, []
                for pt in parts:
                    if acc >= cut.start(): break
                    keep.append(pt[: max(0, cut.start() - acc)] if acc + len(pt) + 1 > cut.start() else pt); acc += len(pt) + 1
                parts = keep
            # chunks: a physical line that starts a new specimen entry after a complete sentence starts a new chunk
            chunks = [parts[0]]
            for pt in parts[1:]:
                if re.match(rf"^(?:\d+\s+)?(?:{MALE}|{FEMALE})(?=[\s*“\"])", pt) and re.search(r"[.”\"\)](?:\s*\S{0,12})?$", chunks[-1].strip()):
                    chunks.append(pt)
                else: chunks[-1] += " " + pt
            nblocks += 1
            name, rank, author, fl = cur if cur else ("", "", "", {"species_context_missing"})
            for ch in chunks:
                for r in parse_material(ch, fl):
                    r["scientificName"] = name; r["taxonRank"] = rank; r["scientificNameAuthorship"] = author
                    rows.append(r)
    out = []
    for n, r in enumerate(rows, 1):
        r["occurrenceID"] = f"PDR2010-{n:03d}"; r["qc_flags"] = "; ".join(sorted(r.pop("_flags")))
        r["publishedIn"] = PUB; r["associatedReferences"] = PUB
        out.append({c: r.get(c, "") for c in COLUMNS})
    with open(prefix + ".csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS); w.writeheader(); w.writerows(out)
    with open(prefix + ".md", "w", encoding="utf8") as f:
        f.write("| " + " | ".join(COLUMNS) + " |\n| " + " | ".join(["---"]*len(COLUMNS)) + " |\n")
        for r in out: f.write("| " + " | ".join(str(r[c]).replace("|", "/") for c in COLUMNS) + " |\n")
    print(f"MATERIAL blocks: {nblocks} (COMPARATIVE MATERIAL skipped: {ncomp}) -> {len(out)} rows")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
