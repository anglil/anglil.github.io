"""
Sequence preparation, per-upload features, training rows, baselines and
scoring for the creator predictor. Torch-free, so the whole data path and the
baselines can be checked without the training stack.

The target is the country of the next upload (ISO 3166-1 alpha-3), over a
fixed vocabulary of every country in geo_data.json plus UNK at index 0.
Regions are never predicted directly; they are sums of country probabilities.
"""
import math
import re

import numpy as np

import creator_geo as G
from creator_data import published_dt

CONTEXT = 16            # uploads of history the decoder attends over
NUM_FEATURES = 20
CHANNEL_BALANCE = 0.0   # off: rebalancing channels (0.5) hurt destination ranking in the
                        # Dec 2026 ablation (see RUN_ABLATIONS in train_and_export.py)

# Title cues. Since 2023, 80% of uploads titled "Part 2", "Ep. 3", "Day 4"...
# were followed by another video in the same country, against 56% overall;
# "final", "leaving", "goodbye" 40%.
_PART = re.compile(r"\b(?:part|pt\.?|ep\.?|episode|day|chapter|ph\u1ea7n|t\u1eadp|ng\u00e0y|parte|d[i\u00ed]a|teil)"
                   r"\s*#?\s*(\d{1,3})\b", re.I)
_FINAL = re.compile(r"\b(?:final|finale|last days?|leaving|goodbye|farewell|my last)\b", re.I)
_LINK = re.compile(r"https?://|youtu\.?be|www\.", re.I)
# Candidate-country inputs (model input cand_feats, one row per country):
# named in the latest upload's text, named in the last 3 uploads' text, and
# other creators' moves from the current country (transition prior; zeros
# while USE_TRANSITION_PRIOR is off). Since 2023, the upload before a move
# named the next country in 15% of moves.
N_CAND = 3
EMBED_CHARS = 500       # well inside MiniLM's 256-token window, Python and JS alike

VOCAB = ["UNK"] + G.VOCAB_COUNTRIES
IDX = {c: i for i, c in enumerate(VOCAB)}
C = len(VOCAB)
UNK = 0
REGIONS = list(G.REGION_ORDER)
REGION_IDX = {r: i for i, r in enumerate(REGIONS)}
COUNTRY_REGION = np.array([-1] + [REGION_IDX[G.region_of(c)] for c in G.VOCAB_COUNTRIES])
REGION_ONEHOT = np.zeros((C, len(REGIONS)), dtype=np.float32)
for _i in range(1, C):
    REGION_ONEHOT[_i, COUNTRY_REGION[_i]] = 1.0

_LAT = np.array([0.0] + [G.COUNTRIES[c]["lat"] for c in G.VOCAB_COUNTRIES])
_LON = np.array([0.0] + [G.COUNTRIES[c]["lon"] for c in G.VOCAB_COUNTRIES])


def _dist_matrix():
    p = math.pi / 180.0
    la, lo = _LAT[:, None] * p, _LON[:, None] * p
    h = (0.5 - np.cos(la.T - la) / 2
         + np.cos(la) * np.cos(la.T) * (1 - np.cos(lo.T - lo)) / 2)
    d = 12742.0 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
    d[0, :] = d[:, 0] = 0.0
    return d


DIST_KM = _dist_matrix()          # (C, C) between representative points, for scoring

PAD_FEATS = [0.0] * (NUM_FEATURES - 1) + [1.0]


def prepare(vids):
    """Annotate one creator's labelled uploads (oldest first) in place.

    Every derived value is rounded to what recent_sequences.json stores, so
    the features the page receives are computed from exactly these numbers.
    Coordinates: uploader-declared if present, else the country's
    representative point, else carried forward from the previous upload.
    """
    prev_t, ff_country, ff_coords = None, "UNK", None
    for v in vids:
        t = published_dt(v)
        gap = 7.0 if prev_t is None else max(0.0, (t - prev_t).total_seconds() / 86400.0)
        v["ts"] = t
        v["date"] = t.strftime("%Y-%m-%d")
        v["doy"] = t.timetuple().tm_yday
        v["gap_days"] = round(gap, 3)
        if v["country"] != "UNK":
            ff_country = v["country"]
        if v.get("geo"):
            coords, has_geo = (round(v["geo"][0], 4), round(v["geo"][1], 4)), 1.0
        elif v["country"] != "UNK":
            coords, has_geo = G.rep_point(v["country"]), 0.0
        else:
            coords, has_geo = (ff_coords or (0.0, 0.0)), 0.0
        v["lat"], v["lon"], v["has_geo"] = float(coords[0]), float(coords[1]), has_geo
        v["country_ff"] = ff_country
        v["region"] = G.region_of(v["country"]) if v["country"] != "UNK" else "UNK"
        v["named"] = named_countries(v)
        ff_coords, prev_t = coords, t
    return vids


def named_countries(v):
    """Vocabulary indices of the countries an upload's own text names: title,
    description with the channel's boilerplate removed (creator_geo) and lines
    holding links dropped ("next episode: <link>" is usually added after the
    next video is out), and tags. Uses v["text_snapshot"] when present: the
    text as first seen, before any later edits."""
    snap = v.get("text_snapshot")
    if snap:
        title, desc, tags = snap.get("title") or "", snap.get("description") or "", snap.get("tags") or []
    else:
        title, desc, tags = v.get("title") or "", v.get("desc_clean") or "", v.get("tags_clean") or []
    lines = [ln for ln in desc.splitlines() if ln.strip() and not _LINK.search(ln)]
    found = set(G.find_flags(title))
    for part in [title + " \n " + " \n ".join(lines)] + list(tags):
        found |= {iso for iso, _, _ in G.find_places(part)}
    return sorted(IDX[i] for i in found if i in IDX)


def _named_window(vids, end):
    """(named in upload end-1, named in uploads end-3 .. end-1) as index lists."""
    if end <= 0:
        return [], []
    last = list(vids[end - 1].get("named", []))
    recent = sorted({i for v in vids[max(0, end - 3):end] for i in v.get("named", [])})
    return last, recent


def title_cues(title):
    """(log1p(part number) / 3, has a part number, says final/leaving)."""
    m = _PART.search(title or "")
    n = int(m.group(1)) if m else 0
    return (math.log1p(n) / 3.0 if m else 0.0, 1.0 if m else 0.0,
            1.0 if _FINAL.search(title or "") else 0.0)


def _recent_mobility(vids, i, k):
    """Over the last k labelled transitions up to upload i: smoothed share of
    stays; and distinct labelled countries among the last k uploads."""
    stays = n = 0
    j = i
    while j > 0 and n < k:
        a, b = vids[j - 1]["country"], vids[j]["country"]
        if a != "UNK" and b != "UNK":
            stays += a == b
            n += 1
        j -= 1
    seen = {v["country"] for v in vids[max(0, i - k + 1):i + 1] if v["country"] != "UNK"}
    return (stays + 0.5) / (n + 1.0), len(seen) / float(k)


def step_features(vids):
    """Per-upload numeric vector (NUM_FEATURES wide).

    The page receives these precomputed in recent_sequences.json rather than
    rebuilding them in JavaScript, so there is no second implementation to
    drift out of step. The last entry (is_pad) must stay last: the page sets
    it on left-padding.
    """
    feats, dwell_c, dwell_r, days_in = [], 0, 0, 0.0
    for i, v in enumerate(vids):
        prev = vids[i - 1] if i > 0 else None
        same_country = (prev is not None and v["country_ff"] != "UNK"
                        and v["country_ff"] == prev["country_ff"])
        if same_country:
            dwell_c += 1
            days_in += v["gap_days"]
        else:
            dwell_c, days_in = 0, 0.0
        same_region = (prev is not None and v["country_ff"] != "UNK" and prev["country_ff"] != "UNK"
                       and G.region_of(v["country_ff"]) == G.region_of(prev["country_ff"]))
        dwell_r = dwell_r + 1 if same_region else 0
        moved = G.haversine(prev["lat"], prev["lon"], v["lat"], v["lon"]) if prev else 0.0
        ang = 2.0 * math.pi * v["doy"] / 365.25
        stay10, distinct10 = _recent_mobility(vids, i, 10)
        stay30, _ = _recent_mobility(vids, i, 30)
        part_n, has_part, says_final = title_cues(v.get("title", ""))
        feats.append([
            v["lat"] / 90.0,
            v["lon"] / 180.0,
            math.log1p(v["gap_days"]),
            math.log1p(v["duration_min"]),
            math.sin(ang),
            math.cos(ang),
            math.log1p(dwell_r),                 # consecutive uploads in this region
            math.log1p(dwell_c),                 # ... and in this country: a move becomes due
            math.log1p(moved) / 10.0,
            v["has_geo"],
            math.log1p(v["views"]) / 20.0,
            1.0 if v["country"] == "UNK" else 0.0,
            math.log1p(days_in) / 6.0,           # days since arriving in this country
            stay10,                              # how often this channel stayed lately
            stay30,
            distinct10,                          # countries among its last 10 uploads
            part_n,                              # "Part 2", "Ep. 3", "Day 4": more to come
            has_part,
            says_final,                          # "final", "leaving": a move is likely
            0.0,                                 # is_pad; 1.0 on left-padding (keep last)
        ])
    return feats


def embed_text(v):
    """Text for the sentence embedding, boilerplate removed. Shipped verbatim
    to the page so the browser embeds the same string."""
    lines = [ln for ln in (v.get("desc_clean") or "").splitlines() if ln.strip()][:4]
    tags = ", ".join(v.get("tags_clean") or [])
    return f"{v['title']}. {tags}. {' '.join(lines)}"[:EMBED_CHARS]


def _window(vids, feats, end, emb_offset):
    start = max(0, end - CONTEXT)
    n_pad = CONTEXT - (end - start)
    locs = [UNK] * n_pad + [IDX[vids[k]["country"]] for k in range(start, end)]
    sem = [0] * n_pad + [emb_offset + k for k in range(start, end)]
    num = [PAD_FEATS] * n_pad + feats[start:end]
    cur = next((loc for loc in reversed(locs) if loc != UNK), UNK)
    return locs, sem, num, cur


def build_rows(vids, c_idx, emb_offset):
    """One row per upload that has a predecessor: the window before it, the
    creator's country counts over all earlier uploads, and its country.

    sem_idx points into a global embedding table whose row 0 is the zero
    padding vector; this creator's upload k is row emb_offset + k.
    """
    feats = step_features(vids)
    hist = np.zeros(C, dtype=np.float32)
    rows = []
    for end in range(len(vids)):
        if end > 0:
            locs, sem, num, cur = _window(vids, feats, end, emb_offset)
            named1, named3 = _named_window(vids, end)
            rows.append({
                "creator": c_idx, "locs": locs, "sem_idx": sem, "num": num,
                "named1": named1, "named3": named3,
                "hist": hist.copy(), "y": IDX[vids[end]["country"]], "cur": cur,
                "y_gap": math.log1p(vids[end]["gap_days"]),
                "raw_gap": vids[end]["gap_days"], "date": vids[end]["ts"],
                "vid": vids[end].get("video_id"),
            })
        if vids[end]["country"] != "UNK":
            hist[IDX[vids[end]["country"]]] += 1
    return rows


def forecast_row(vids, c_idx, emb_offset):
    """The window ending at the newest upload, predicting the one not yet posted."""
    feats = step_features(vids)
    locs, sem, num, cur = _window(vids, feats, len(vids), emb_offset)
    hist = np.zeros(C, dtype=np.float32)
    for v in vids:
        if v["country"] != "UNK":
            hist[IDX[v["country"]]] += 1
    named1, named3 = _named_window(vids, len(vids))
    return {"creator": c_idx, "locs": locs, "sem_idx": sem, "num": num, "hist": hist,
            "named1": named1, "named3": named3,
            "cur": cur, "y": UNK, "y_gap": 0.0, "raw_gap": 0.0, "date": vids[-1]["ts"]}


# ---------------------------------------------------------------------------
# Baselines and scoring (numpy)
# ---------------------------------------------------------------------------
def frequency_baseline(train_rows, test_rows, n_creators, alpha=1.0):
    """P(stay) = the creator's stay rate in training; when moving, P(c) is
    proportional to how often this creator has been to c, plus alpha times the
    corpus-wide share of c. What the model has to beat."""
    glob = np.bincount([r["y"] for r in train_rows if r["y"] != UNK], minlength=C).astype(float)
    glob[UNK] = 0
    glob /= max(1.0, glob.sum())
    stay_n = np.full(n_creators, 7.0)
    tot_n = np.full(n_creators, 10.0)
    for r in train_rows:
        if r["y"] != UNK and r["cur"] != UNK:
            stay_n[r["creator"]] += r["y"] == r["cur"]
            tot_n[r["creator"]] += 1
    stay = stay_n / tot_n
    P = np.zeros((len(test_rows), C))
    for i, r in enumerate(test_rows):
        w = r["hist"] + alpha * glob + 1e-4
        w[UNK] = 0
        if r["cur"] != UNK:
            w[r["cur"]] = 0
            w = w / w.sum() * (1 - stay[r["creator"]])
            w[r["cur"]] = stay[r["creator"]]
        else:
            w = w / w.sum()
        P[i] = w
    return P


def score(P, rows, label="", log=True):
    """Country-level and rolled-up region metrics for probability rows P
    (n, C) aligned with `rows`. UNK targets are label failures, not places,
    so they are not scored; the UNK column is never a prediction."""
    y = np.array([r["y"] for r in rows])
    cur = np.array([r["cur"] for r in rows])
    keep = y != UNK
    if not keep.any():
        return {"n": 0}
    P, y, cur = P[keep].astype(float), y[keep], cur[keep]
    P[:, UNK] = 0.0
    P /= P.sum(1, keepdims=True)
    n = len(y)
    order = np.argsort(-P, axis=1)
    ar = np.arange(n)

    def topk(k):
        return float((order[:, :k] == y[:, None]).any(1).mean())

    res = {"n": n, "top1": topk(1), "top3": topk(3), "top5": topk(5),
           "nll": float(-np.log(np.clip(P[ar, y], 1e-9, 1)).mean()),
           "persistence_top1": float((cur == y).mean())}

    moved = (y != cur) & (cur != UNK)
    if moved.any():
        Pm = P[moved].copy()
        Pm[np.arange(moved.sum()), cur[moved]] = 0.0
        om = np.argsort(-Pm, axis=1)[:, :5]
        res["move_top5"] = float((om == y[moved][:, None]).any(1).mean())
        res["move_rate"] = float(moved.mean())

    R = P @ REGION_ONEHOT
    ry = COUNTRY_REGION[y]
    ro = np.argsort(-R, axis=1)
    res["region_top1"] = float((ro[:, 0] == ry).mean())
    res["region_top3"] = float((ro[:, :3] == ry[:, None]).any(1).mean())

    # Distance between the top guess and the truth, and the probability-
    # weighted distance: how far off the forecast is, in km.
    res["top1_km_mean"] = float(DIST_KM[order[:, 0], y].mean())
    res["expected_km_mean"] = float((P * DIST_KM[:, y].T).sum(1).mean())

    known = cur != UNK
    if known.any():
        p_stay = P[known, cur[known]]
        stayed = (y[known] == cur[known]).astype(float)
        # Stay vs move, the call the page's headline makes: actual share of
        # stays, the mean predicted P(stay), and how often "P(stay) > 0.5"
        # matched what happened.
        res["stay_rate"] = float(stayed.mean())
        res["p_stay_mean"] = float(p_stay.mean())
        res["stay_brier"] = float(((p_stay - stayed) ** 2).mean())
        res["stay_call_acc"] = float(((p_stay > 0.5) == (stayed == 1)).mean())
        n_pos, n_neg = stayed.sum(), (1 - stayed).sum()
        if n_pos and n_neg:
            ranks = np.empty(len(p_stay))
            ranks[np.argsort(p_stay, kind="mergesort")] = np.arange(1, len(p_stay) + 1)
            res["stay_auc"] = float((ranks[stayed == 1].sum() - n_pos * (n_pos + 1) / 2)
                                    / (n_pos * n_neg))
    res = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items()}
    if log:
        shown = ("top1", "top3", "top5", "nll", "move_top5", "region_top1",
                 "stay_auc", "top1_km_mean")
        print(f"  {label:34} n={n:4d} " + " ".join(
            f"{k}={res[k]}" for k in shown if k in res), flush=True)
    return res


ZERO_C = np.zeros(C, dtype=np.float32)


def transition_tables(rows, n_creators):
    """Country-to-country moves in `rows` (current country -> the next upload's,
    when they differ): over all creators, and per creator."""
    T = np.zeros((C, C), dtype=np.float32)
    Tc = np.zeros((n_creators, C, C), dtype=np.float32)
    for r in rows:
        a, b = r["cur"], r["y"]
        if a != UNK and b != UNK and a != b:
            T[a, b] += 1.0
            Tc[r["creator"], a, b] += 1.0
    return T, Tc


def other_moves(T, Tc, creator, cur):
    """Moves out of `cur` made by every OTHER creator. A creator's own path is
    already in its visit counts, and counting it here would let a training
    window see its own answer (the likely reason an earlier transition prior
    overfit)."""
    if cur == UNK:
        return ZERO_C
    return np.maximum(T[cur] - Tc[creator, cur], 0.0)


def attach_transitions(rows, T, Tc, use=True):
    """Copies of rows with "trans": other creators' moves out of the current country."""
    return [{**r, "trans": other_moves(T, Tc, r["creator"], r["cur"]) if use else ZERO_C}
            for r in rows]


def strip_named(rows):
    """Copies of rows without the named-country inputs (for ablations)."""
    return [{**r, "named1": [], "named3": []} for r in rows]


def cand_array(rows):
    """(n, C, N_CAND) float32: named in the last upload, named in the last 3,
    other creators' moves from the current country (raw counts)."""
    out = np.zeros((len(rows), C, N_CAND), dtype=np.float32)
    for i, r in enumerate(rows):
        if r.get("named1"):
            out[i, r["named1"], 0] = 1.0
        if r.get("named3"):
            out[i, r["named3"], 1] = 1.0
        tr = r.get("trans")
        if tr is not None:
            out[i, :, 2] = tr
    out[:, UNK, :] = 0.0
    return out


def cand_sparse(row):
    """{country: [named last, named last 3, other creators' moves]} for nonzero rows."""
    a = cand_array([row])[0]
    return {VOCAB[j]: [round(float(x), 4) for x in a[j]] for j in np.nonzero(a.any(1))[0]}


def per_channel(P, rows, names, only=None):
    """score() for each creator separately (rows carry the creator index)."""
    by = {}
    for i, r in enumerate(rows):
        by.setdefault(r["creator"], []).append(i)
    out = {}
    for ci in sorted(by):
        if only is not None and names[ci] not in only:
            continue
        idx = np.array(by[ci])
        out[names[ci]] = score(P[idx], [rows[i] for i in idx], log=False)
    return out


def print_channel_table(title, table, names):
    cols = [("n", "n", "{:d}"), ("stay_rate", "stays", "{:.0%}"), ("p_stay_mean", "P(stay)", "{:.0%}"),
            ("stay_call_acc", "stay/move call", "{:.0%}"), ("top1", "top1", "{:.0%}"),
            ("top5", "top5", "{:.0%}"), ("move_top5", "move top5", "{:.0%}"),
            ("region_top1", "region", "{:.0%}"), ("nll", "nll", "{:.2f}")]
    print(f"\n  {title}")
    print("    " + f"{'':18}" + "".join(f"{h:>15}" for _, h, _ in cols))
    for nm in names:
        m = table.get(nm)
        if not m or not m.get("n"):
            continue
        print("    " + f"{nm:18}" + "".join(
            f"{(fmt.format(m[k]) if m.get(k) is not None else '-'):>15}" for k, _, fmt in cols))


def recency_weights(rows, halflife_days):
    """Exponential decay toward the newest example. Move rates rise across
    the timeline, so two-year-old behaviour should not count equally."""
    newest = max(r["date"] for r in rows)
    ages = np.array([(newest - r["date"]).total_seconds() / 86400.0 for r in rows])
    return 0.5 ** (ages / halflife_days)


def training_weights(rows, halflife_days, balance=CHANNEL_BALANCE):
    """Recency weights, rebalanced across channels: a channel whose windows
    carry total recency weight W gets W^(1 - balance) in total, so channels
    that upload a lot (most of which stay put) do not drown out the rest.
    balance=1 would weight every channel equally, letting a channel with a
    handful of recent uploads dominate per upload; 0.5 is the compromise.
    Off by default (CHANNEL_BALANCE): it did not help held out. Normalised to
    mean 1."""
    w = recency_weights(rows, halflife_days)
    if balance:
        cid = np.array([r["creator"] for r in rows])
        tot = np.bincount(cid, weights=w)
        w = w * np.maximum(tot[cid], 1e-9) ** (-balance)
    return w / w.mean()
