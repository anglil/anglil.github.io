"""
Generate scripts/geo_data.json: the country table the predictor labels with
and predicts over.

Sources are the ISO 3166-1/3166-2 tables from Debian's iso-codes (the same
files pycountry ships) and the tz database's zone.tab for a representative
point per country. Hand-curated corrections live in creator_geo.py. Rerun
only when those change; the output is committed so CI never needs it.

Run:  python scripts/build_geo_data.py [iso-codes json dir] [zone.tab]
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import creator_geo as G

ISO_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "/usr/share/iso-codes/json")
ZONE_TAB = Path(sys.argv[2] if len(sys.argv) > 2 else "/usr/share/zoneinfo/zone.tab")
OUT = Path(__file__).with_name("geo_data.json")

# Countries whose state/province names are useful in English-language titles
# (or in the one Vietnamese channel). Elsewhere ISO 3166-2 uses local-language
# or transliterated forms nobody types ("Altajskij kraj").
SUBDIV_COUNTRIES = {
    "US", "CA", "AU", "MX", "BR", "CO", "AR", "PE", "CL", "EC", "BO", "VE",
    "GT", "IN", "PK", "TR", "TH", "VN", "PH", "ID", "JP", "CN", "MY", "KE",
    "NG", "ZA", "MA", "IR", "LK", "BD", "NP", "GB", "KG",
}
# Subdivision names that are ordinary words, people, brands, or shared with a
# better-known place elsewhere.
SUBDIV_STOPLIST = {
    "highland", "angus", "st helens", "berkshire", "norfolk", "suffolk",
    "distrito federal", "distrito capital", "santander", "choco", "cesar",
    "formosa", "la rioja", "rio negro", "san juan", "san luis", "santa fe",
    "la libertad", "san martin", "el oro", "santa elena", "merida", "falcon",
    "miranda", "portuguesa", "trujillo", "el progreso", "san marcos",
    "santa rosa", "hoa binh", "thai binh", "laguna", "antique", "kochi",
    "miyazaki", "rivers", "delta", "plateau", "free state", "north west",
    "mountain province", "isabela", "rizal", "aurora", "akita", "quezon",
    "kalinga", "nandi", "busia", "lumbini", "central province",
    "western province", "eastern province", "southern province",
    "northern province", "north central", "north western", "uva",
    "district of columbia", "washington", "jalapa", "loreto", "pasco",
    "salta", "magdalena", "caldas", "cauca", "sucre", "bolivar", "amazonas",
    "colon", "independencia", "la union", "valle", "victoria",
    "enfield", "trang", "lima", "sabah", "kandy", "royal", "golden",
}
SUBDIV_DROP_WORDS = {"sheng", "shi", "zizhiqu", "zhuangzu", "huizu", "uygur",
                     "oblysy", "qalasy", "viloyati", "respublikasi", "sar"}
SUBDIV_DROP_IF_CONTAINS = ("taiwan", "xianggang", "aomen", "hong kong", "macao")


def parse_iso6709(s):
    """zone.tab coordinates (+DDMM+DDDMM or +DDMMSS+DDDMMSS) -> (lat, lon)."""
    def part(p, deg_digits):
        sign = -1 if p[0] == "-" else 1
        d = p[1:]
        deg = int(d[:deg_digits]); mins = int(d[deg_digits:deg_digits + 2])
        secs = int(d[deg_digits + 2:deg_digits + 4]) if len(d) > deg_digits + 2 else 0
        return sign * (deg + mins / 60 + secs / 3600)
    split = max(s.rfind("+"), s.rfind("-"))
    lat_s, lon_s = s[:split], s[split:]
    return round(part(lat_s, 2), 3), round(part(lon_s, 3), 3)


def clean_iso_name(name: str):
    """'Korea, Republic of' -> ['republic of korea'];
    'Holy See (Vatican City State)' -> ['holy see', 'vatican city state']."""
    out = []
    base = name
    if "(" in name:
        base = name.split("(")[0].strip()
        out.append(name.split("(")[1].rstrip(")").strip())
    if "," in base:
        head, tail = [t.strip() for t in base.split(",", 1)]
        out.append(f"{tail} {head}")          # comma-swapped full form only
    else:
        out.append(base)
    return out


def main():
    iso1 = json.loads((ISO_DIR / "iso_3166-1.json").read_text("utf-8"))["3166-1"]
    iso2 = json.loads((ISO_DIR / "iso_3166-2.json").read_text("utf-8"))["3166-2"]

    zone_pts = {}
    for line in ZONE_TAB.read_text("utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        cc, coord = line.split("\t")[:2]
        zone_pts.setdefault(cc, parse_iso6709(coord))   # first listed zone

    countries = {}
    name_phrases = {}
    for c in iso1:
        a3, a2 = c["alpha_3"], c["alpha_2"]
        if a3 in G.EXCLUDED:
            continue
        display = G.DISPLAY_NAME_OVERRIDES.get(a3) or c.get("common_name") or c["name"]
        pt = G.REP_POINT_OVERRIDES.get(a3) or zone_pts.get(a2)
        if pt is None:
            raise SystemExit(f"no representative point for {a3}")
        countries[a3] = {"a2": a2, "num": c.get("numeric"), "name": display,
                         "flag": c.get("flag", ""), "lat": pt[0], "lon": pt[1],
                         "region": G.COUNTRY_TO_REGION.get(a3)}
        for raw in [display, c.get("common_name"), c.get("official_name"),
                    *clean_iso_name(c["name"])]:
            if not raw:
                continue
            p = G.normalize(raw)
            if len(p) >= 4 and p not in G.NAME_BLOCKLIST:
                name_phrases.setdefault(p, a3)

    a3 = "XKX"
    pt = G.REP_POINT_OVERRIDES[a3]
    countries[a3] = {"a2": "XK", "num": None, "name": "Kosovo", "flag": "🇽🇰",
                     "lat": pt[0], "lon": pt[1], "region": G.COUNTRY_TO_REGION[a3]}
    name_phrases["kosovo"] = a3

    missing_region = [k for k, v in countries.items() if not v["region"]]
    if missing_region:
        raise SystemExit(f"no region for {missing_region}")

    a2_to_a3 = {v["a2"]: k for k, v in countries.items()}
    candidates = defaultdict(set)
    for sd in iso2:
        cc = sd["code"][:2]
        if cc not in SUBDIV_COUNTRIES or sd["type"] == "Outlying area":
            continue
        raw = sd["name"].split("[")[0]
        forms = clean_iso_name(raw.strip())
        if cc == "MX":
            forms += [f.split(" de ")[0] for f in forms if " de " in f]
        for f in forms:
            words = [w for w in G.normalize(f).split() if w not in SUBDIV_DROP_WORDS]
            p = " ".join(words)
            if any(bad in p for bad in SUBDIV_DROP_IF_CONTAINS):
                continue
            if len(p) < 5 or p in SUBDIV_STOPLIST or p in G.NAME_BLOCKLIST:
                continue
            if p == "ciudad" or p in name_phrases:
                continue
            if p.startswith("region ") or p.endswith(" region"):
                continue
            candidates[p].add(a2_to_a3[cc])
    subdivision_phrases = {p: next(iter(isos)) for p, isos in sorted(candidates.items())
                           if len(isos) == 1}

    OUT.write_text(json.dumps({
        "source": "ISO 3166-1/3166-2 (Debian iso-codes) + tz zone.tab; see build_geo_data.py",
        "countries": dict(sorted(countries.items())),
        "name_phrases": dict(sorted(name_phrases.items())),
        "subdivision_phrases": subdivision_phrases,
    }, ensure_ascii=False, indent=0), "utf-8")
    per = defaultdict(int)
    for iso in subdivision_phrases.values():
        per[iso] += 1
    print(f"wrote {OUT}: {len(countries)} countries, {len(name_phrases)} name phrases, "
          f"{len(subdivision_phrases)} subdivision phrases "
          f"({', '.join(f'{k}:{v}' for k, v in sorted(per.items(), key=lambda kv: -kv[1])[:12])} ...)")


if __name__ == "__main__":
    main()
