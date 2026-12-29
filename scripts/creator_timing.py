"""
When will the next upload come? The model's timing head gives one number per
forecast: the centre of y = log1p(days to the next upload). A single number goes
stale: once that many days pass with no upload, the date it implies lies in the
past. So the timing forecast here is a distribution, and the page conditions it
on the time already elapsed.

The distribution of y is the model's centre plus a per-channel offset, plus a
per-channel scale times a shape shared by all channels. Offsets, scales and the
shape come from the model's held-out errors in the rolling-origin folds: the
shape is the empirical distribution of the standardised errors (shipped as a
quantile table, with an exponential tail past its last entry), so long breaks
are as common in the forecast as they were in held-out data. Offsets and scales
are shrunk toward the pooled values, as most channels have few held-out windows.

Given no upload in the first t days, the page shows the median (and a 50% range)
of what is left; it moves later as t grows, so it never falls into the past.

Also here: each displayed channel's gap history, so the page can say how unusual
the current silence is.
"""
import math
from datetime import timedelta

import numpy as np

SHRINK_K = 25.0            # pseudo-samples pulling a channel toward the pooled fit
SCALE_BOUNDS = (0.05, 2.5)
OFFSET_BOUND = 1.5
# Probability levels of the shipped quantile table: dense in the tails.
P_GRID = ([0.001, 0.0025, 0.005, 0.01, 0.02, 0.035, 0.05, 0.075]
          + [round(0.1 + 0.025 * i, 3) for i in range(33)]
          + [0.925, 0.95, 0.965, 0.98, 0.99, 0.995, 0.9975, 0.999])
HISTORY_YEARS = 5
HISTORY_CAP = 200          # most recent gaps kept per channel
HISTORY_MIN = 8
# Used only if there is no held-out data (e.g. a fine-tune with no prior fit):
# a Laplace shape with unit mean absolute deviation.
DEFAULT_SHAPE = {"p": P_GRID,
                 "e": [round(math.log(2 * p) if p < 0.5 else -math.log(2 * (1 - p)), 4)
                       for p in P_GRID]}


def _mad(r, m):
    return float(np.mean(np.abs(r - m))) if len(r) else float("nan")


def fit_spread(residuals, names, k=SHRINK_K):
    """residuals: {name: array of y - model centre} from held-out windows.
    Returns {"shape": quantile table, "_pooled": {m, s}, name: {m, s, n}}."""
    parts = [np.asarray(residuals.get(n, []), dtype=float) for n in names]
    pooled = np.concatenate(parts) if any(len(p) for p in parts) else np.zeros(0)
    if len(pooled) < 50:
        return {"shape": DEFAULT_SHAPE, "_pooled": {"m": 0.0, "s": 0.5, "n": int(len(pooled))},
                **{n: {"m": 0.0, "s": 0.5, "n": 0} for n in names}}
    m0 = float(np.median(pooled))
    s0 = _mad(pooled, m0)
    lo, hi = SCALE_BOUNDS
    out = {"_pooled": {"m": round(m0, 4), "s": round(s0, 4), "n": int(len(pooled))}}
    std = []
    for n, r in zip(names, parts):
        if len(r) == 0:
            out[n] = {"m": round(m0, 4), "s": round(s0, 4), "n": 0}
            continue
        m = (len(r) * float(np.median(r)) + k * m0) / (len(r) + k)
        m = max(-OFFSET_BOUND, min(OFFSET_BOUND, m))
        s = (len(r) * _mad(r, m) + k * s0) / (len(r) + k)
        s = min(hi, max(lo, s))
        out[n] = {"m": round(m, 4), "s": round(s, 4), "n": int(len(r))}
        std.append((r - m) / s)
    e = [round(float(x), 4) for x in np.quantile(np.concatenate(std), P_GRID)]
    for i in range(1, len(e)):                  # strictly increasing after rounding
        e[i] = max(e[i], round(e[i - 1] + 1e-4, 4))
    out["shape"] = {"p": P_GRID, "e": e}
    return out


def _tail_rate(shape):
    """Exponential tail scale past the table's ends, from its outermost levels."""
    p, e = shape["p"], shape["e"]
    up = max(1e-3, (e[-1] - e[-4]) / math.log((1 - p[-4]) / (1 - p[-1])))
    dn = max(1e-3, (e[3] - e[0]) / math.log(p[3] / p[0]))
    return dn, up


def cdf_std(z, shape):
    """P(E <= z) for the standardised shape."""
    p, e = shape["p"], shape["e"]
    dn, up = _tail_rate(shape)
    if z <= e[0]:
        return p[0] * math.exp((z - e[0]) / dn)
    if z >= e[-1]:
        return 1.0 - (1.0 - p[-1]) * math.exp(-(z - e[-1]) / up)
    return float(np.interp(z, e, p))


def ppf_std(q, shape):
    """Inverse of cdf_std."""
    p, e = shape["p"], shape["e"]
    dn, up = _tail_rate(shape)
    if q <= p[0]:
        return e[0] + dn * math.log(q / p[0])
    if q >= p[-1]:
        return e[-1] - up * math.log((1.0 - q) / (1.0 - p[-1]))
    return float(np.interp(q, p, e))


def survival_std(z, shape):
    """P(E > z), computed without cancellation in the upper tail."""
    p, e = shape["p"], shape["e"]
    _, up = _tail_rate(shape)
    if z >= e[-1]:
        return (1.0 - p[-1]) * math.exp(-(z - e[-1]) / up)
    return 1.0 - cdf_std(z, shape)


def pit(y, centre, s, shape):
    return np.array([cdf_std((yi - ci) / si, shape)
                     for yi, ci, si in zip(np.atleast_1d(y), np.atleast_1d(centre), np.atleast_1d(s))])


def conditional_days(p, elapsed_days, centre, s, shape):
    """Days after the last upload by which the next one arrives with probability
    p, given none in the first elapsed_days. Mirrors condDays() in the page."""
    zt = (math.log1p(max(0.0, elapsed_days)) - centre) / s
    _, up = _tail_rate(shape)
    if zt >= shape["e"][-1]:                    # already in the exponential tail: memoryless
        z = zt - up * math.log(1.0 - p)
    else:
        target = (1.0 - p) * survival_std(zt, shape)     # P(E > z) we want
        if target < 1.0 - shape["p"][-1]:
            z = shape["e"][-1] + up * math.log((1.0 - shape["p"][-1]) / target)
        else:
            z = ppf_std(1.0 - target, shape)
    return max(elapsed_days, math.expm1(centre + s * z))


def calibration(u):
    """How well the predicted distributions fit held-out outcomes (u = PIT values).
    cover50/cover80: share inside the central 50%/80% intervals. after_qXX: among
    uploads that came later than the XX-th percentile (a silence that long), the
    share that came by the conditional median the page would then show; 0.5 is
    right, lower means the page would keep moving the date too early."""
    u = np.asarray(u, float)
    if len(u) == 0:
        return {"n": 0}
    out = {"n": int(len(u)),
           "cover50": round(float(np.mean((u >= 0.25) & (u <= 0.75))), 3),
           "cover80": round(float(np.mean((u >= 0.10) & (u <= 0.90))), 3),
           "below_median": round(float(np.mean(u < 0.5)), 3)}
    for a in (0.5, 0.75, 0.9):
        tail = u[u > a]
        out[f"after_q{int(a * 100)}"] = {
            "n": int(len(tail)),
            "by_cond_median": round(float(np.mean(tail <= 1 - (1 - a) / 2)), 3) if len(tail) else None}
    return out


def evaluate(folds, names):
    """folds: list of (creator_idx array, y array, model centre array), one per
    rolling-origin fold. Returns (spread fitted on all folds, calibration report).
    The report has two parts: in-sample for the spread (all folds), and an honest
    one where the spread is fitted on the earlier folds and checked on the last."""
    def residuals(sel):
        res = {n: [] for n in names}
        for c, y, mu in sel:
            for ci, r in zip(c, y - mu):
                res[names[ci]].append(float(r))
        return res

    def pits(spread, sel):
        u = []
        for c, y, mu in sel:
            q = [spread.get(names[ci], spread["_pooled"]) for ci in c]
            u.append(pit(y, mu + np.array([x["m"] for x in q]), np.array([x["s"] for x in q]),
                         spread["shape"]))
        return np.concatenate(u) if u else np.zeros(0)

    spread = fit_spread(residuals(folds), names)
    report = {"in_sample": calibration(pits(spread, folds))}
    if len(folds) >= 2:
        early = fit_spread(residuals(folds[:-1]), names)
        report["last_fold_holdout"] = calibration(pits(early, folds[-1:]))
    return spread, report


def gap_history(vids, now, years=HISTORY_YEARS, cap=HISTORY_CAP, min_gaps=HISTORY_MIN):
    """Completed gaps (days) between consecutive long-form uploads, sorted, from
    the last `years` years (at most `cap` of the most recent; at least min_gaps)."""
    pairs = [(vids[i - 1]["ts"], float(vids[i]["gap_days"])) for i in range(1, len(vids))]
    cutoff = now - timedelta(days=365.25 * years)
    keep = [p for p in pairs if p[0] >= cutoff][-cap:]
    if len(keep) < min_gaps:
        keep = pairs[-min_gaps:]
    return {"since": keep[0][0].strftime("%Y-%m-%d") if keep else None,
            "gaps": sorted(round(g, 1) for _, g in keep)}
