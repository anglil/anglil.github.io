"""
Pretrained representation of every country in the creator predictor's
vocabulary, for the destination model (creator_dest.py): the country's English
Wikipedia summary, embedded with the same sentence model the pipeline already
uses (all-MiniLM-L6-v2), plus its land neighbours from Wikidata.

The embedding puts countries that Wikipedia describes alike near each other
(history, geography, economy, culture), so a channel's taste for the places it
has filmed can carry over to similar places it has never been. The model
learns a correction to each vector on every training run; this file is only
the starting point, rebuilt by hand when needed (country_semantics workflow).

Sources: Wikidata (CC0) for the ISO 3166-1 alpha-3 -> article mapping and
borders; Wikipedia page summaries (CC BY-SA) as the text that is embedded.
Only the vectors, article titles and borders are kept, not the text.

Writes scripts/country_semantics.npz (iso, vec) and country_semantics.json.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import creator_geo as G  # noqa: E402

UA = {"User-Agent": "anglil.github.io creator-predictor (https://github.com/anglil/anglil.github.io)"}
OUT = Path(__file__).resolve().parent
SPARQL = "https://query.wikidata.org/sparql"


def wikidata():
    """{iso3: [(enwiki title, sitelinks), ...]} and border pairs (iso3, iso3)."""
    q_titles = """
    SELECT ?iso ?article ?links WHERE {
      ?item wdt:P298 ?iso ; wikibase:sitelinks ?links .
      ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> .
    }"""
    q_borders = """
    SELECT DISTINCT ?a ?b WHERE {
      ?x wdt:P298 ?a ; wdt:P47 ?y . ?y wdt:P298 ?b .
    }"""
    out = {}
    for row in requests.get(SPARQL, params={"query": q_titles, "format": "json"}, headers=UA,
                            timeout=120).json()["results"]["bindings"]:
        iso = row["iso"]["value"]
        title = row["article"]["value"].rsplit("/wiki/", 1)[-1]
        out.setdefault(iso, []).append((requests.utils.unquote(title), int(row["links"]["value"])))
    for v in out.values():
        v.sort(key=lambda t: -t[1])
    time.sleep(1)
    pairs = {(r["a"]["value"], r["b"]["value"]) for r in requests.get(
        SPARQL, params={"query": q_borders, "format": "json"}, headers=UA,
        timeout=120).json()["results"]["bindings"]}
    return out, pairs


def summary(title):
    r = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_"), safe=""),
                     headers=UA, timeout=30)
    if r.status_code != 200:
        return None
    d = r.json()
    if d.get("type") != "standard" or not d.get("extract"):
        return None
    return d.get("title") or title, d["extract"]


def main():
    vocab = list(G.VOCAB_COUNTRIES)
    titles, pairs = wikidata()
    texts, meta = [], {}
    for iso in vocab:
        name = G.COUNTRIES[iso]["name"]
        got = None
        for cand in [t for t, _ in titles.get(iso, [])][:3] + [name]:
            got = summary(cand)
            time.sleep(0.2)
            if got:
                break
        title, extract = got if got else (None, "")
        texts.append(f"{name}. {extract}"[:1500])
        meta[iso] = {"title": title, "chars": len(extract)}
        print(f"{iso} {name:32} -> {title} ({len(extract)} chars)", flush=True)
    lat = {c: G.COUNTRIES[c]["lat"] for c in vocab}
    lon = {c: G.COUNTRIES[c]["lon"] for c in vocab}
    for iso in vocab:
        nb = sorted({b for a, b in pairs if a == iso and b in meta and b != iso
                     and G.haversine(lat[iso], lon[iso], lat[b], lon[b]) < 3000})
        meta[iso]["borders"] = nb

    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    vec = model.encode(texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False)
    np.savez(OUT / "country_semantics.npz", iso=np.array(vocab), vec=vec.astype(np.float16))
    missing = [i for i in vocab if not meta[i]["title"]]
    with open(OUT / "country_semantics.json", "w", encoding="utf-8") as f:
        json.dump({"built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                   "text": "English Wikipedia page summary (CC BY-SA), prefixed with the country's name",
                   "articles_and_borders": "Wikidata (CC0): ISO 3166-1 alpha-3 (P298), shares border with (P47), "
                                           "neighbours under 3,000 km apart",
                   "embedding": "sentence-transformers/all-MiniLM-L6-v2, normalised, float16",
                   "missing_summary": missing, "countries": meta}, f, indent=1, ensure_ascii=False)
    print(f"\n{len(vocab)} countries, {len(missing)} without a summary: {missing}")
    # Sanity check: each country's nearest neighbours in the embedding.
    sim = vec @ vec.T
    for iso in ("KEN", "AFG", "VEN", "JPN", "PRK", "MNG", "BRA", "NOR"):
        if iso in vocab:
            i = vocab.index(iso)
            near = [vocab[j] for j in np.argsort(-sim[i])[1:7]]
            print(f"  nearest to {iso}: {near}")


if __name__ == "__main__":
    main()
