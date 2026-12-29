"""
Stay-or-move calibration, fitted on the model's held-out (rolling-origin) folds.

1. Recalibration. logit P'(stay) = a + d_channel + b * logit P(stay), a penalised
   logistic regression on held-out windows, weighted toward the newest, so the
   stay odds follow how each channel travels now. d_channel is shrunk toward 0.

2. Time since the last upload. Gaps that end in a move run longer than gaps that
   end in a stay (since 2023, 1.55x at the median channel, ~5x for Bald and
   Bankrupt and Harald Baldr). So once e days have passed with no upload,
       P(stay | gap > e) = p' S_stay(e) / (p' S_stay(e) + (1 - p') S_move(e)),
   where S_x is the survival of log1p(gap) under the timing shape (see
   creator_timing.py), centred on the model's timing output plus a per-channel
   offset for gaps that ended in a stay or a move. At e = 0 this is p'.

The page applies both (mirrors apply() below) and rescales the other countries
so the probabilities still sum to 1.
"""
import math

import numpy as np

import creator_timing as TM

RECAL_L2_CHANNEL = 5.0       # pseudo-observations behind each channel offset
RECAL_L2_GLOBAL = 2.0        # pull on (a, b) toward (0, 1): the identity map
HALFLIFE_DAYS = 365.0        # recency of held-out windows in the fit
OFFSET_K = 15.0              # pseudo-samples behind each per-outcome gap offset
# No change: used if a fine-tune finds no calibration from a full train.
IDENTITY = {"a": 0.0, "b": 1.0,
            "_pooled": {"d": 0.0, "m_stay": 0.0, "s_stay": 0.5, "m_move": 0.0, "s_move": 0.5}}


def _logit(p):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def _sigmoid(z):
    return 0.5 * (1.0 + np.tanh(0.5 * np.asarray(z, float)))     # no overflow


def _weights(dates):
    newest = max(dates)
    age = np.array([(newest - d).total_seconds() / 86400.0 for d in dates])
    w = 0.5 ** (age / HALFLIFE_DAYS)
    return w * (len(w) / w.sum())


def fit_recal(x, y, c, w, k):
    """Newton on the penalised, weighted log loss. Returns (a, b, d[k])."""
    n = len(x)
    X = np.zeros((n, 2 + k))
    X[:, 0], X[:, 1] = 1.0, x
    X[np.arange(n), 2 + c] = 1.0
    pen = np.r_[RECAL_L2_GLOBAL, RECAL_L2_GLOBAL, np.full(k, RECAL_L2_CHANNEL)]
    prior = np.r_[0.0, 1.0, np.zeros(k)]
    theta = prior.copy()
    for _ in range(50):
        p = _sigmoid(X @ theta)
        g = X.T @ (w * (p - y)) + pen * (theta - prior)
        H = (X * (w * p * (1 - p))[:, None]).T @ X + np.diag(pen)
        step = np.linalg.solve(H, g)
        theta -= step
        if np.abs(step).max() < 1e-8:
            break
    return float(theta[0]), float(theta[1]), theta[2:]


def fit_offsets(r, stay, c, names):
    """Per channel and outcome: median and mean |deviation| of r = log1p(gap) -
    model timing centre, shrunk toward the pooled values for that outcome."""
    out = {}
    pooled = {}
    for key, sel in (("stay", stay == 1), ("move", stay == 0)):
        rr = r[sel]
        m0 = float(np.median(rr)) if len(rr) else 0.0
        s0 = float(np.mean(np.abs(rr - m0))) if len(rr) else 0.5
        pooled[key] = (m0, s0)
    for ci, name in enumerate(names):
        q = {}
        for key, sel in (("stay", stay == 1), ("move", stay == 0)):
            rr = r[sel & (c == ci)]
            m0, s0 = pooled[key]
            n = len(rr)
            m = (n * float(np.median(rr)) + OFFSET_K * m0) / (n + OFFSET_K) if n else m0
            s = (n * float(np.mean(np.abs(rr - m))) + OFFSET_K * s0) / (n + OFFSET_K) if n else s0
            q[f"m_{key}"], q[f"s_{key}"] = round(m, 4), round(max(0.05, s), 4)
        out[name] = q
    out["_pooled"] = {"m_stay": round(pooled["stay"][0], 4), "s_stay": round(max(0.05, pooled["stay"][1]), 4),
                      "m_move": round(pooled["move"][0], 4), "s_move": round(max(0.05, pooled["move"][1]), 4)}
    return out


def fit(data, names, recal=True):
    """data: dict of arrays from the held-out folds (see collect()). With
    recal=False the stay odds are left as the model gives them (identity map)
    and only the per-outcome gap offsets are fitted."""
    w = _weights(data["date"])
    if recal:
        a, b, d = fit_recal(_logit(data["p"]), data["stay"], data["c"], w, len(names))
    else:
        a, b, d = 0.0, 1.0, np.zeros(len(names))
    offs = fit_offsets(data["y_gap"] - data["g"], data["stay"], data["c"], names)
    out = {"a": round(a, 4), "b": round(b, 4), "_pooled": dict(offs["_pooled"], d=0.0)}
    for ci, name in enumerate(names):
        out[name] = dict(offs[name], d=round(float(d[ci]), 4))
    return out


def apply(p0, name, cal, elapsed_days=0.0, g=None, shape=None):
    """P(stay) after recalibration and, if g (the model's log1p-gap centre) and
    shape are given, after conditioning on elapsed_days with no upload.
    Mirrors stayOdds() in the page."""
    q = cal.get(name) or cal["_pooled"]
    p1 = float(_sigmoid(cal["a"] + q["d"] + cal["b"] * _logit(p0)))
    if g is None or shape is None or elapsed_days <= 0:
        return p1
    y = math.log1p(elapsed_days)
    s_stay = TM.survival_std((y - g - q["m_stay"]) / q["s_stay"], shape)
    s_move = TM.survival_std((y - g - q["m_move"]) / q["s_move"], shape)
    num, den = p1 * s_stay, p1 * s_stay + (1 - p1) * s_move
    return num / den if den > 0 else p1


def collect(P, gaps, rows):
    """Held-out windows with a known current country and target."""
    keep = [i for i, r in enumerate(rows) if r["y"] != 0 and r["cur"] != 0]
    P = np.asarray(P, float)
    p = np.array([P[i, rows[i]["cur"]] / max(1e-9, 1.0 - P[i, 0]) for i in keep])
    return {"c": np.array([rows[i]["creator"] for i in keep], dtype=int),
            "p": p,
            "stay": np.array([float(rows[i]["y"] == rows[i]["cur"]) for i in keep]),
            "g": np.log1p(np.maximum(np.asarray(gaps, float)[keep], -0.999)),
            "y_gap": np.array([rows[i]["y_gap"] for i in keep], dtype=float),
            "date": [rows[i]["date"] for i in keep],
            "idx": np.array(keep, dtype=int)}


def _concat(parts):
    out = {}
    for k in parts[0]:
        out[k] = (sum((p[k] for p in parts), []) if isinstance(parts[0][k], list)
                  else np.concatenate([p[k] for p in parts]))
    return out


def _logloss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def evaluate(folds, names, shape, recal=True, focus=()):
    """Honest check: each fold k >= 2 is scored with a calibration fitted on the
    folds before it. Reports the stay-or-move log loss and call accuracy, raw vs
    recalibrated, and the elapsed-time update on windows whose gap exceeded e.
    Recalibrating on older folds can hurt when channels change how they travel,
    which is why train_and_export keeps it only if this check says it helps."""
    rep = {"forecast_time": {}, "forecast_time_shown": {}, "after_silence": {}}
    raw_all, cal_all, y_all, c_all, el = [], [], [], [], {7: [], 14: [], 30: []}
    for k in range(1, len(folds)):
        cal = fit(_concat(folds[:k]), names, recal=recal)
        f = folds[k]
        p1 = np.array([apply(p, names[c], cal) for p, c in zip(f["p"], f["c"])])
        raw_all.append(f["p"]); cal_all.append(p1); y_all.append(f["stay"]); c_all.append(f["c"])
        gap_days = np.expm1(f["y_gap"])
        for e in el:
            sel = np.where(gap_days > e)[0]
            for i in sel:
                p2 = apply(f["p"][i], names[f["c"][i]], cal, e, f["g"][i], shape)
                el[e].append((f["p"][i], p1[i], p2, f["stay"][i]))
    raw, p1, y, cc = map(np.concatenate, (raw_all, cal_all, y_all, c_all))
    shown = np.isin(cc, [names.index(f) for f in focus if f in names])
    for part, sel in (("forecast_time", np.ones(len(y), bool)), ("forecast_time_shown", shown)):
        if not sel.any():
            continue
        for key, p in (("raw", raw), ("recalibrated", p1)):
            rep[part][key] = {"n": int(sel.sum()), "logloss": round(_logloss(p[sel], y[sel]), 4),
                              "call_acc": round(float(((p[sel] > 0.5) == (y[sel] == 1)).mean()), 4),
                              "mean_p": round(float(p[sel].mean()), 4)}
        rep[part]["actual_stay_rate"] = round(float(y[sel].mean()), 4)
    for e, rows in el.items():
        if not rows:
            continue
        a = np.array(rows)
        rep["after_silence"][f"{e}d"] = {
            "n": int(len(a)), "actual_stay_rate": round(float(a[:, 3].mean()), 4),
            **{f"{nm}_mean_p": round(float(a[:, j].mean()), 4) for j, nm in enumerate(("raw", "recal", "elapsed"))},
            **{f"{nm}_logloss": round(_logloss(a[:, j], a[:, 3]), 4) for j, nm in enumerate(("raw", "recal", "elapsed"))}}
    return rep


def adjust_probs(P, rows, p_new):
    """Rescale probability rows so P[i, cur] = p_new[i] and the rest sum to 1 - p_new."""
    P = np.array(P, dtype=float, copy=True)
    for i, r in enumerate(rows):
        cur = r["cur"]
        if cur == 0:
            continue
        P[i, 0] = 0.0
        tot = P[i].sum()
        P[i] /= tot
        old = P[i, cur]
        rest = 1.0 - old
        if rest > 1e-12:
            P[i] *= (1.0 - p_new[i]) / rest
        P[i, cur] = p_new[i]
    return P
