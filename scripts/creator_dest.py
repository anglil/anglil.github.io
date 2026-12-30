"""
Where the next upload is: a hurdle model over countries, fitted on every
upload whose previous country is known.

  P(stay)               logistic regression on the channel's recent habits
                        (how often it stayed lately, run length so far against
                        its usual runs, title cues such as "Part 3" or
                        "leaving", ...).
  P(country | it moves) a blend of two models of the destination:
    copy model          (generative) the next country is copied from one of a
                        few sources: the channel's own visits, moves out of
                        the current country (its own and other channels'),
                        nearby countries, what every channel films, countries
                        named in its recent uploads, countries like the ones
                        it films, or anywhere. The mixing weights are fitted by
                        maximum likelihood.
    choice model        (discriminative) a conditional logit over per-country
                        inputs, with each channel's coefficients pulled toward
                        the shared ones (partial pooling): a channel's own
                        style where its data supports it, everyone's habits
                        where not.

Countries also carry a pretrained representation: each one's Wikipedia
summary, embedded (scripts/country_semantics.npz, built by
build_country_semantics.py). The choice model learns a taste vector over it
(shared, plus each channel's deviation) and a correction to each country's
vector, refitted on every training run starting from the previous run's, so
a country never filmed by a channel still scores by how much it resembles
the places the channel does film.

Optionally (text_emb), each upload's own text -- title, tags and description,
without the lines that hold links -- is embedded with the same sentence model
and compared with every country's vector: how much the latest uploads read
like each country, as inputs to the choice and stay models.

Every input of an upload is computed as of the channel's previous upload,
from uploads published before then: what the forecast knows right after the
previous video. Recency weights: half-life HALFLIFE_DAYS.

Used by train_and_export.py (folds, final fit, forecasts) and walk_forward.py.
"""
import math
import re
from collections import Counter, deque
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logsumexp

import creator_features as CF
import creator_geo as G

C, IDX, VOCAB, UNK = CF.C, CF.IDX, CF.VOCAB, CF.UNK
D = CF.DIST_KM.astype(np.float32)
REG = CF.COUNTRY_REGION
NREG = len(CF.REGIONS)
LAT, LON = CF._LAT, CF._LON

HALFLIFE_DAYS = 365.0
POOL_LAM = 30.0            # pull of each channel's coefficients toward the shared ones
COPY_WEIGHT = 0.4          # the copy model's share of the destination blend
STAY_L2 = 1.0
SEM_DIM = 16               # country vectors are projected to this many dimensions
SEM_LAM = 10.0             # pull of the learned country corrections toward 0
TASTE_LAM = 30.0           # pull of each channel's taste vector toward the shared one
SEM_PATH = Path(__file__).resolve().parent / "country_semantics.npz"
TEXT_CHARS = 1000          # roughly the sentence model's 256-token window
TEXT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

ARRIVE = re.compile(r"\b(?:welcome to|arriv\w*|first (?:day|night|time|impressions?)|day 1|landed|entering|"
                    r"my first)\b", re.I)
TRANSIT = re.compile(r"\b(?:border|crossing|cross(?:ed)? into|airport|flight|flying|fly(?:ing)? to|train to|"
                     r"bus to|ferry|overland|road trip|hitchhik\w*|visa)\b", re.I)

DEST_NAMES = ["log visits", "ever visited", "in last 16", "dist/1000", "near", "same region", "popularity",
              "named last", "named last 3", "home", "visited recently", "region affinity",
              "moves from here, other channels", "moves from here, own", "never filmed by any channel",
              "other channels' uploads 60d", "other channels' uploads 365d", "other channels there now",
              "direction of travel x near", "back to previous", "similar channels' share",
              "season (all channels)", "season (own)", "named in last title",
              "never visited x appetite for new", "home x uploads away"]
SEM_NAMES = ["resembles channel's countries", "resembles current country", "resembles recent trip",
             "shares a land border"]
TEXT_NAMES = ["last upload's text reads like it", "last 3 uploads' text reads like it (max)"]
# Itinerary memory: countries the channel's recent uploads named and it has
# not filmed since (an announced route, a "coming up" list, a trip plan).
USE_ITINERARY = False
ITIN_NAMES = ["named in last 8, not filmed since", "named in last 16, not filmed since",
              "named in last 64, not filmed since", "mentions not yet followed (decayed)"]
# Publishing clock: a channel that publishes at a regular local hour reveals
# the time zone it publishes from, often the next country's before any video
# from there is out. Local hour of an upload = UTC hour + the filmed country's
# solar offset (longitude / 15); the channel's usual local hour is their
# circular mean; the time zone a new upload was published from is that usual
# hour minus its UTC hour. Weighted by how regular the channel's hour is.
USE_PUBLISH_CLOCK = False
CLOCK_NAMES = ["published from its time zone (last upload)", "published from its time zone (last 3)"]
CLOCK_STAY_NAMES = ["last upload published from away"]
TEXT_STAY_NAMES = ["last upload's text reads like here, margin over elsewhere"]
COPY_SOURCES = ["own visits", "own moves from here", "other channels' moves from here", "nearby countries",
                "what every channel films", "named in recent uploads", "anywhere"]
STAY_NAMES = ["bias", "stay share, last 10", "stay share, last 30", "uploads here", "days here",
              "gap before last upload", "part number", "final/leaving", "here is home", "visits here",
              "named elsewhere last", "own stay rate", "named here last", "run-length hazard",
              "arrival cue", "transit cue", "title names elsewhere", "other channels here now"]


def load_semantics(path=SEM_PATH):
    """(C, 384) unit vectors aligned with VOCAB (UNK and missing countries 0),
    or None if the file is absent."""
    if not Path(path).exists():
        return None
    z = np.load(path)
    E = np.zeros((C, z["vec"].shape[1]), np.float32)
    for iso, v in zip(z["iso"], z["vec"]):
        if str(iso) in IDX:
            E[IDX[str(iso)]] = v.astype(np.float32)
    return E


def load_borders(path=SEM_PATH.with_suffix(".json")):
    """(C, C) bool: land neighbours (Wikidata), or None if the file is absent."""
    import json
    if not Path(path).exists():
        return None
    A = np.zeros((C, C), bool)
    for iso, rec in json.load(open(path, encoding="utf-8"))["countries"].items():
        for b in rec.get("borders", []):
            if iso in IDX and b in IDX:
                A[IDX[iso], IDX[b]] = A[IDX[b], IDX[iso]] = True
    return A


def _title_named(title):
    found = set(G.find_flags(title)) | {iso for iso, _, _ in G.find_places(title)}
    return [IDX[i] for i in found if i in IDX]


def dest_text(v):
    """An upload's own words for the text inputs: title, tags and description
    lines without links (a "next episode: <link>" line is usually added after
    the next video is out), channel boilerplate removed. Uses the text as
    first seen (v["text_snapshot"]) when there is one."""
    snap = v.get("text_snapshot")
    if snap:
        title, desc, tags = snap.get("title") or "", snap.get("description") or "", snap.get("tags") or []
    else:
        title, desc, tags = v.get("title") or "", v.get("desc_clean") or "", v.get("tags_clean") or []
    lines = [ln.strip() for ln in desc.splitlines() if ln.strip() and not CF._LINK.search(ln)]
    return f"{title}. {', '.join(tags)}. {' '.join(lines)}"[:TEXT_CHARS]


def embed_texts(per_creator, names, cache_path=""):
    """{video id: unit vector} of dest_text for every upload, embedded with
    TEXT_MODEL; cached per upload and recomputed only when the text changes."""
    import hashlib
    keys, texts = [], []
    for name in names:
        for v in per_creator[name]:
            keys.append(v["video_id"])
            texts.append(dest_text(v))
    hashes = [hashlib.sha1(t.encode("utf-8")).hexdigest()[:16] for t in texts]
    cache = {}
    if cache_path and Path(cache_path).exists():
        z = np.load(cache_path, allow_pickle=False)
        cache = {k: (h, v) for k, h, v in zip(z["keys"], z["hashes"], z["vecs"])}
    vecs = np.zeros((len(texts), 384), np.float32)
    need = []
    for i, (k, h) in enumerate(zip(keys, hashes)):
        hit = cache.get(k)
        if hit is not None and hit[0] == h:
            vecs[i] = hit[1]
        else:
            need.append(i)
    if need:
        from sentence_transformers import SentenceTransformer
        vecs[need] = SentenceTransformer(TEXT_MODEL).encode([texts[i] for i in need], normalize_embeddings=True,
                                                             batch_size=64, show_progress_bar=False)
    vecs = vecs.astype(np.float16).astype(np.float32)
    if cache_path:
        Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
        np.savez(cache_path, keys=np.array(keys), hashes=np.array(hashes), vecs=vecs.astype(np.float16))
    print(f"upload texts: {len(need)} embedded, {len(texts) - len(need)} from cache")
    return dict(zip(keys, vecs))


class Corpus:
    """Inputs for every upload of every channel, computed in publication order.

    ups: dicts {"c": channel index, "id": video id, "t": aware datetime,
    "y": country index (UNK = 0), "n": [country indices its text names],
    "title": str}, any order. Events are the uploads with a known country
    whose channel had a known current country; `fc` holds each channel's
    inputs after its newest upload (the forecast)."""

    def __init__(self, ups, n_channels, sem=None, borders=None, text_emb=None):
        ups = sorted(ups, key=lambda u: u["t"])
        self.n_channels = n_channels
        self.sem = sem
        self.text = text_emb if (text_emb and sem is not None) else None
        self.borders = borders if borders is not None else np.zeros((C, C), bool)
        self.E16 = None
        if sem is not None:
            nz = np.abs(sem).sum(1) > 0
            mu = sem[nz].mean(0)
            _, _, Vt = np.linalg.svd(sem[nz] - mu, full_matrices=False)
            P = (sem - mu) @ Vt[:SEM_DIM].T
            P[~nz] = 0.0
            self.E16 = (P / max(1e-9, P[nz].std())).astype(np.float32)
        nd = len(DEST_NAMES) + (len(SEM_NAMES) if sem is not None else 0)
        self.text_col = nd
        nd += len(TEXT_NAMES) if self.text is not None else 0
        self.itin = USE_ITINERARY and sem is not None
        self.itin_col = nd
        nd += len(ITIN_NAMES) if self.itin else 0
        self.clock = USE_PUBLISH_CLOCK and sem is not None
        self.clock_col = nd
        nd += len(CLOCK_NAMES) if self.clock else 0
        self.n_dest = nd
        self.stay_names = (STAY_NAMES + (TEXT_STAY_NAMES if self.text is not None else [])
                           + (CLOCK_STAY_NAMES if USE_PUBLISH_CLOCK and sem is not None else []))
        st = [{"vis": np.zeros(C, np.float32), "reg": np.zeros(NREG, np.float32), "last": np.full(C, -1),
               "k": 0, "cur": 0, "prev_d": 0, "win": deque(maxlen=16), "named": deque(maxlen=3), "pairs": [],
               "dwell": 0, "arrived": None, "prev_t": None, "gap_prev": 7.0, "title": "",
               "trans": np.zeros((C, C), np.float32), "vm": np.zeros((C, 12), np.float32), "runs": [],
               "moves": 0, "new_moves": 0, "since_home": 0,
               "prof": np.zeros(sem.shape[1], np.float32) if sem is not None else None,
               "trip": deque(maxlen=16), "ids": deque(maxlen=3), "mentions": deque(maxlen=64),
               "local": deque(maxlen=60), "utc": deque(maxlen=3)}
              for _ in range(n_channels)]
        self._st = st
        g = {"pop": np.zeros(C, np.float32), "trans": np.zeros((C, C), np.float32),
             "win": {60: deque(), 365: deque()}, "tot": {60: np.zeros(C), 365: np.zeros(C)},
             "per": {60: np.zeros((n_channels, C)), 365: np.zeros((n_channels, C))},
             "cur_c": np.zeros(n_channels, int), "cur_t": np.full(n_channels, -1e18),
             "month": np.zeros((C, 12)), "runs": Counter(), "VIS": np.zeros((n_channels, C))}
        self._g = g
        pending = [None] * n_channels
        Xd, Xs, meta = [], [], []
        for u in ups:
            ci = u["c"]
            if pending[ci] is not None and u["y"] and pending[ci][2]:
                xd, xs, cur = pending[ci]
                Xd.append(xd); Xs.append(xs)
                meta.append((ci, u["t"].timestamp(), u["y"], cur, u["id"]))
            self._update(u)
            pending[ci] = self._features(ci, u["t"]) if st[ci]["cur"] else (None, None, 0)
        self.Xd = np.stack(Xd) if Xd else np.zeros((0, C, nd), np.float32)
        self.Xs = np.array(Xs, np.float32) if Xs else np.zeros((0, len(self.stay_names)), np.float32)
        self.ci = np.array([m[0] for m in meta], int)
        self.t = np.array([m[1] for m in meta])
        self.y = np.array([m[2] for m in meta], int)
        self.cur = np.array([m[3] for m in meta], int)
        self.ids = [m[4] for m in meta]
        self.stay = (self.y == self.cur).astype(float)
        self.mask = self._mask(self.cur)
        self.fc = {ci: pending[ci] for ci in range(n_channels) if pending[ci] is not None and pending[ci][2]}
        self.index = {vid: i for i, vid in enumerate(self.ids)}

    @staticmethod
    def _mask(cur):
        M = np.ones((len(cur), C), bool)
        M[:, UNK] = False
        M[np.arange(len(cur)), cur] = False
        return M

    # ---- state -----------------------------------------------------------
    def _update(self, u):
        s, g, ci, y, t = self._st[u["c"]], self._g, u["c"], u["y"], u["t"]
        ts = t.timestamp()
        s["k"] += 1
        if s["prev_t"] is not None:
            s["gap_prev"] = max(0.0, (t - s["prev_t"]).total_seconds() / 86400.0)
        s["prev_t"] = t
        s["title"] = u.get("title") or ""
        s["named"].append([j for j in u.get("n", []) if 0 < j < C])
        s["win"].append(y)
        s["ids"].append(u.get("id"))
        s["mentions"].append((s["k"], [j for j in u.get("n", []) if 0 < j < C]))
        utc_h = t.hour + t.minute / 60.0
        s["utc"].append(utc_h)
        if not y:
            return
        mo = t.month - 1
        if s["cur"]:
            s["pairs"].append(y == s["cur"])
            if y != s["cur"]:
                g["trans"][s["cur"], y] += 1
                s["trans"][s["cur"], y] += 1
                s["runs"].append(s["dwell"] + 1)
                g["runs"][s["dwell"] + 1] += 1
                s["moves"] += 1
                s["new_moves"] += int(s["vis"][y] == 0)
                s["prev_d"] = s["cur"]
        if y == s["cur"]:
            s["dwell"] += 1
        else:
            s["dwell"], s["arrived"] = 0, t
        s["local"].append((utc_h + LON[y] / 15.0) % 24)
        s["vis"][y] += 1
        s["reg"][REG[y]] += 1
        s["last"][y] = s["k"]
        s["cur"] = y
        s["vm"][y, mo] += 1
        home = int(np.argmax(s["vis"]))
        s["since_home"] = 0 if y == home else s["since_home"] + 1
        g["pop"][y] += 1
        g["month"][y, mo] += 1
        g["VIS"][ci, y] += 1
        for w in (60, 365):
            g["win"][w].append((ts, ci, y))
            g["tot"][w][y] += 1
            g["per"][w][ci, y] += 1
        g["cur_c"][ci], g["cur_t"][ci] = y, ts
        if self.sem is not None:
            s["prof"] = 0.97 * s["prof"] + self.sem[y]
            s["trip"].append(y)

    def _features(self, ci, t):
        """Destination inputs (C, n_dest) and stay inputs for channel ci's
        next upload, as of time t (its newest upload)."""
        s, g = self._st[ci], self._g
        a = s["cur"]
        ts = t.timestamp()
        for w in (60, 365):
            q = g["win"][w]
            while q and q[0][0] < ts - w * 86400:
                _, cc, yy = q.popleft()
                g["tot"][w][yy] -= 1
                g["per"][w][cc, yy] -= 1
        X = np.zeros((C, self.n_dest), np.float32)
        X[:, 0] = np.log1p(s["vis"])
        X[:, 1] = s["vis"] > 0
        w16 = np.bincount([c for c in s["win"] if c], minlength=C)[:C]
        X[:, 2] = np.log1p(w16)
        X[:, 3] = D[a] / 1000.0
        X[:, 4] = np.exp(-D[a] / 800.0)
        X[:, 5] = REG == REG[a]
        X[:, 6] = np.log1p(g["pop"])
        named_last = s["named"][-1] if s["named"] else []
        if named_last:
            X[named_last, 7] = 1.0
        if s["named"]:
            X[list(set().union(*map(set, s["named"]))), 8] = 1.0
        home = int(np.argmax(s["vis"])) if s["vis"].max() > 0 else 0
        if home:
            X[home, 9] = 1.0
        since = np.where(s["last"] >= 0, s["k"] - s["last"], 10 ** 6)
        X[:, 10] = np.exp(-since / 10.0)
        X[:, 11] = np.log1p(np.r_[0.0, s["reg"][REG[1:]]])
        X[:, 12] = np.log1p(np.maximum(g["trans"][a] - s["trans"][a], 0))
        X[:, 13] = np.log1p(s["trans"][a])
        X[:, 14] = g["pop"] == 0
        X[:, 15] = np.log1p(np.maximum(g["tot"][60] - g["per"][60][ci], 0))
        X[:, 16] = np.log1p(np.maximum(g["tot"][365] - g["per"][365][ci], 0))
        rec = g["cur_t"] > ts - 30 * 86400
        rec[ci] = False
        now = np.bincount(g["cur_c"][rec], minlength=C)[:C]
        X[:, 17] = np.log1p(now)
        p = s["prev_d"]
        if p:
            cl = math.cos(math.radians(LAT[a]))
            v1 = np.array([((LON[a] - LON[p] + 180) % 360 - 180) * cl, LAT[a] - LAT[p]])
            v2 = np.stack([((LON - LON[a] + 180) % 360 - 180) * cl, LAT - LAT[a]], 1)
            n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2, axis=1)
            cos = np.where((n1 > 0) & (n2 > 0), v2 @ v1 / np.maximum(n1 * n2, 1e-9), 0.0)
            X[:, 18] = cos * np.exp(-D[a] / 800.0)
            X[p, 19] = 1.0
        V = g["VIS"]
        nv = np.linalg.norm(V[ci])
        if nv > 0:
            sim = V @ V[ci] / np.maximum(np.linalg.norm(V, axis=1) * nv, 1e-9)
            sim[ci] = 0
            share = V / np.maximum(V.sum(1, keepdims=True), 1)
            X[:, 20] = np.log1p(100 * (sim @ share) / max(sim.sum(), 1e-9))
        m = t.month - 1
        mm = [(m - 1) % 12, m, (m + 1) % 12]
        X[:, 21] = np.log((g["month"][:, mm].sum(1) + 1) / (g["month"].sum(1) * 0.25 + 1))
        X[:, 22] = np.log1p(s["vm"][:, mm].sum(1))
        tn = _title_named(s["title"])
        if tn:
            X[tn, 23] = 1.0
        X[:, 24] = (s["vis"] == 0) * math.log((s["new_moves"] + 1) / (s["moves"] - s["new_moves"] + 1))
        if home:
            X[home, 25] = math.log1p(s["since_home"])
        if self.sem is not None:
            E = self.sem
            pr = s["prof"]
            npr = np.linalg.norm(pr)
            if npr > 0:
                X[:, 26] = E @ (pr / npr)
            X[:, 27] = E @ E[a]
            trip = [c for c in s["trip"] if c]
            if trip:
                tv = E[trip].mean(0)
                X[:, 28] = E @ (tv / max(np.linalg.norm(tv), 1e-9))
            X[:, 29] = self.borders[a]
        margin = 0.0
        if self.text is not None:
            sims = [self.sem @ self.text[i] for i in s["ids"] if i in self.text]
            last = s["ids"][-1] if s["ids"] else None
            if last in self.text:
                X[:, self.text_col] = self.sem @ self.text[last]
                others = np.delete(X[1:, self.text_col], a - 1)
                margin = float(X[a, self.text_col] - others.max())
            if sims:
                X[:, self.text_col + 1] = np.max(np.stack(sims), axis=0)
        if self.itin:
            k_now, c0 = s["k"], self.itin_col
            for k_m, named in s["mentions"]:
                age = k_now - k_m
                for j in named:
                    if s["last"][j] >= k_m:         # filmed in or after the upload that named it
                        continue
                    if age < 8:
                        X[j, c0] = 1.0
                    if age < 16:
                        X[j, c0 + 1] = 1.0
                    X[j, c0 + 2] = 1.0
                    X[j, c0 + 3] += math.exp(-age / 8.0)
            X[:, c0 + 3] = np.log1p(X[:, c0 + 3])
        away = 0.0
        if self.clock and len(s["local"]) >= 10 and s["utc"]:
            ang = np.array(s["local"]) * (2 * np.pi / 24)
            sn, cs = np.sin(ang).mean(), np.cos(ang).mean()
            L, conc = math.atan2(sn, cs) * 24 / (2 * np.pi), math.hypot(sn, cs)
            tz_last = L - s["utc"][-1]
            ua = np.array(s["utc"]) * (2 * np.pi / 24)
            tz_3 = L - math.atan2(np.sin(ua).mean(), np.cos(ua).mean()) * 24 / (2 * np.pi)
            zone = LON / 15.0
            X[:, self.clock_col] = conc * np.cos((zone - tz_last) * (2 * np.pi / 24))
            X[:, self.clock_col + 1] = conc * np.cos((zone - tz_3) * (2 * np.pi / 24))
            away = conc * (1 - math.cos((zone[a] - tz_last) * (2 * np.pi / 24)))
        X[UNK] = 0.0
        pairs = s["pairs"]

        def share_(k):
            last = pairs[-k:]
            return (sum(last) + 0.5) / (len(last) + 1.0)
        k = s["dwell"] + 1
        n_ge = sum(1 for L in s["runs"] if L >= k)
        n_eq = sum(1 for L in s["runs"] if L == k)
        G_ge = sum(c for L, c in g["runs"].items() if L >= k)
        G_eq = g["runs"].get(k, 0)
        h0 = (G_eq + 1) / (G_ge + 2)
        h = (n_eq + 5 * h0) / (n_ge + 5)
        _, has_part, final = CF.title_cues(s["title"])
        xs = np.array([
            1.0, math.log(share_(10) / (1 - share_(10))), math.log(share_(30) / (1 - share_(30))),
            math.log1p(s["dwell"]),
            math.log1p((t - s["arrived"]).days if s["arrived"] else 0) / 3.0,
            math.log1p(s["gap_prev"]), has_part, final,
            float(home == a), math.log1p(s["vis"][a]),
            math.log1p(len([j for j in named_last if j != a])),
            math.log((sum(pairs) + 3) / (len(pairs) - sum(pairs) + 2)),
            float(a in named_last),
            math.log((1 - h) / h), float(bool(ARRIVE.search(s["title"]))),
            float(bool(TRANSIT.search(s["title"]))), float(any(j != a for j in tn)),
            math.log1p(now[a])] + ([margin] if self.text is not None else [])
            + ([away] if self.clock else []), np.float32)
        return X, xs, a


# ---- fitting ------------------------------------------------------------------
def recency(t, t0, halflife=HALFLIFE_DAYS):
    w = 0.5 ** (np.maximum(t0 - t, 0) / 86400.0 / halflife)
    return w / max(w.mean(), 1e-12)


def fit_stay(Xs, y, w, l2=STAY_L2):
    def f(b):
        z = Xs @ b
        ll = w * (y * -np.logaddexp(0, -z) + (1 - y) * -np.logaddexp(0, z))
        g = Xs.T @ (w * (expit(z) - y))
        return -ll.sum() + l2 * (b[1:] ** 2).sum(), g + 2 * l2 * np.r_[0, b[1:]]
    return minimize(f, np.zeros(Xs.shape[1]), jac=True, method="L-BFGS-B").x


def _copy_sources(X, M, n_dest_base=len(DEST_NAMES), sem=False):
    """(n, C, k) candidate distributions the copy model mixes."""
    src = [np.expm1(X[:, :, 0]), np.expm1(X[:, :, 13]), np.expm1(X[:, :, 12]), X[:, :, 4],
           np.expm1(X[:, :, 6]), X[:, :, 7] + X[:, :, 8], np.ones(X.shape[:2], np.float32)]
    if sem:
        src.append(np.exp(8.0 * X[:, :, n_dest_base]))
    S = np.stack(src, -1) * M[:, :, None]
    return S / np.maximum(S.sum(1, keepdims=True), 1e-12)


def fit_copy(X, M, y, w, sem=False):
    S = _copy_sources(X, M, sem=sem)
    Sy = S[np.arange(len(y)), y]                       # (n, k)

    def f(a):
        pi = np.exp(a - logsumexp(a))
        p = Sy @ pi + 1e-12
        gpi = (Sy / p[:, None] * w[:, None]).sum(0)
        return -(w * np.log(p)).sum(), -(pi * (gpi - (pi * gpi).sum()))
    a = minimize(f, np.zeros(S.shape[2]), jac=True, method="L-BFGS-B").x
    return np.exp(a - logsumexp(a))


def copy_probs(X, M, pi, sem=False):
    P = _copy_sources(X, M, sem=sem) @ pi
    P = P * M + 1e-12 * M
    return P / P.sum(1, keepdims=True)


def fit_choice(X, M, y, w, ci, n_channels, E16=None, init=None, lam=POOL_LAM):
    """Conditional logit, score = X (b + B[channel]) + (E16 + Delta)(u + U[channel]).
    Returns a dict of parameters. init: a previous fit's parameters (warm start)."""
    n, _, F = X.shape
    d = 0 if E16 is None else E16.shape[1]
    sizes = [F, n_channels * F, d, n_channels * d, C * d]

    def unpack(th):
        out, o = [], 0
        for s_ in sizes:
            out.append(th[o:o + s_]); o += s_
        b, B, u, U, Dl = out
        return b, B.reshape(n_channels, F), u, U.reshape(n_channels, d), Dl.reshape(C, d)

    def f(th):
        b, B, u, U, Dl = unpack(th)
        beta = b[None, :] + B[ci]
        s = np.einsum("ncf,nf->nc", X, beta)
        if d:
            Ec = E16 + Dl                                       # (C, d)
            tau = u[None, :] + U[ci]                            # (n, d)
            s = s + tau @ Ec.T
        s = np.where(M, s, -1e9)
        lse = logsumexp(s, axis=1)
        P = np.exp(s - lse[:, None])
        ll = s[np.arange(n), y] - lse
        Gm = P
        Gm[np.arange(n), y] -= 1
        Gm *= w[:, None]
        gi = np.einsum("nc,ncf->nf", Gm, X)
        gB = np.zeros((n_channels, F))
        np.add.at(gB, ci, gi)
        obj = -(w * ll).sum() + 1e-2 * (b ** 2).sum() + lam * (B ** 2).sum()
        grads = [gi.sum(0) + 2e-2 * b, gB + 2 * lam * B]
        if d:
            gtau = Gm @ Ec                                      # (n, d)
            gU = np.zeros((n_channels, d))
            np.add.at(gU, ci, gtau)
            gD = Gm.T @ tau                                     # (C, d)
            obj += 1e-2 * (u ** 2).sum() + TASTE_LAM * (U ** 2).sum() + SEM_LAM * (Dl ** 2).sum()
            grads += [gtau.sum(0) + 2e-2 * u, gU + 2 * TASTE_LAM * U, gD + 2 * SEM_LAM * Dl]
        else:
            grads += [np.zeros(0)] * 3
        return obj, np.concatenate([gg.ravel() for gg in grads])

    th0 = np.zeros(sum(sizes))
    warm = init is not None and init.get("theta") is not None and len(init["theta"]) == len(th0)
    if warm:
        th0 = np.asarray(init["theta"], float)
    th = minimize(f, th0, jac=True, method="L-BFGS-B", options={"maxiter": 500}).x
    b, B, u, U, Dl = unpack(th)
    return {"b": b, "B": B, "u": u, "U": U, "Delta": Dl, "theta": th, "warm": warm}


def choice_probs(X, M, ci, p, E16=None):
    s = np.einsum("ncf,nf->nc", X, p["b"][None, :] + p["B"][ci])
    if E16 is not None and len(p["u"]):
        s = s + (p["u"][None, :] + p["U"][ci]) @ (E16 + p["Delta"]).T
    s = np.where(M, s, -np.inf)
    return np.exp(s - logsumexp(s, axis=1, keepdims=True))


class Model:
    """Fitted hurdle model. fit() on event indices of a Corpus, before t0."""

    def __init__(self, corpus, use_sem=True):
        self.cp = corpus
        self.use_sem = use_sem and corpus.sem is not None
        self.base = len(DEST_NAMES)

    def _X(self, X):
        return X if self.use_sem else X[:, :, :self.base]

    def fit(self, idx, t0, init=None):
        cp = self.cp
        w = recency(cp.t[idx], t0)
        self.stay_b = fit_stay(cp.Xs[idx], cp.stay[idx], w)
        mv = idx[cp.stay[idx] == 0]
        wm = recency(cp.t[mv], t0)
        Xm = self._X(cp.Xd[mv])
        self.pi = fit_copy(Xm, cp.mask[mv], cp.y[mv], wm, sem=self.use_sem)
        E16 = cp.E16 if self.use_sem else None
        self.choice = fit_choice(Xm, cp.mask[mv], cp.y[mv], wm, cp.ci[mv], cp.n_channels, E16=E16, init=init)
        return self

    def predict(self, Xd, Xs, cur, ci):
        """(P(stay), P(country | move)) for rows of inputs."""
        M = Corpus._mask(cur)
        X = self._X(Xd)
        ps = expit(Xs @ self.stay_b)
        pd = (COPY_WEIGHT * copy_probs(X, M, self.pi, sem=self.use_sem)
              + (1 - COPY_WEIGHT) * choice_probs(X, M, ci, self.choice, self.cp.E16 if self.use_sem else None))
        return ps, pd

    def predict_events(self, idx):
        cp = self.cp
        return self.predict(cp.Xd[idx], cp.Xs[idx], cp.cur[idx], cp.ci[idx])

    def full(self, ps, pd, cur):
        """Country distribution with staying: P[cur] = ps, the rest (1 - ps) pd."""
        P = pd * (1 - ps)[:, None]
        P[np.arange(len(cur)), cur] = ps
        return P

    def state(self):
        """What the next run starts from (JSON-able): the choice model's
        coefficients, taste vectors and learned country corrections."""
        return {"theta": [round(float(x), 6) for x in self.choice["theta"]], "use_sem": self.use_sem,
                "n_channels": self.cp.n_channels}

    def describe(self):
        """Fitted weights in words, for metadata.json."""
        names = DEST_NAMES + (SEM_NAMES + (TEXT_NAMES if self.cp.text is not None else [])
                              + (ITIN_NAMES if self.cp.itin else [])
                              + (CLOCK_NAMES if self.cp.clock else []) if self.use_sem else [])
        out = {"copy_weights": {k: round(float(v), 4) for k, v in zip(COPY_SOURCES + (
                   ["countries like the ones it films"] if self.use_sem else []), self.pi)},
               "blend": {"copy model": COPY_WEIGHT, "choice model": round(1 - COPY_WEIGHT, 4)},
               "stay_coefficients": {k: round(float(v), 4) for k, v in zip(self.cp.stay_names, self.stay_b)},
               "shared_choice_coefficients": {k: round(float(v), 4) for k, v in zip(names, self.choice["b"])},
               "per_channel_pooling": POOL_LAM, "country_representations": self.use_sem,
               "upload_text_inputs": self.use_sem and self.cp.text is not None}
        if self.use_sem:
            corr = np.linalg.norm(self.choice["Delta"], axis=1)
            out["largest_country_corrections"] = [
                {"country": VOCAB[j], "size": round(float(corr[j]), 4)} for j in np.argsort(-corr)[:10]]
        return out


def from_per_creator(per_creator, names, sem=None, borders=None, text_emb=None):
    """Corpus from train_and_export's prepared uploads ({name: [video]})."""
    ups = []
    for ci, name in enumerate(names):
        for v in per_creator[name]:
            ups.append({"c": ci, "id": v["video_id"], "t": v["ts"],
                        "y": IDX.get(v["country"], UNK) if v["country"] != "UNK" else UNK,
                        "n": list(v.get("named", [])), "title": v.get("title") or ""})
    return Corpus(ups, len(names), sem=sem, borders=borders, text_emb=text_emb)
