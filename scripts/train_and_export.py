"""
Unified next-upload predictor for a set of travel channels: which COUNTRY the
next video covers, and when it is published.

Every upload is labelled with an ISO 3166-1 country by creator_geo (uploader
coordinates, location description, flags and place names in title, tags and
description, and label_overrides.json). Two models, both shared across
channels:
  - the country: creator_dest's hurdle model (P(stay) by logistic regression;
    where to, if it moves, by a blend of a copy model and a conditional logit
    with per-channel coefficients and pretrained country representations).
    It predicts a distribution over all countries; regions are only roll-ups.
    Since Dec 2026 it replaces the transformer's country head, which it beat
    in a month-by-month walk-forward test on every upload since 2018 (the
    moved-to country in the top 5 for 41.1% of 2,617 moves, against 35.6%;
    without the country representations 39.6%);
  - the timing: a causal transformer over the last CONTEXT uploads (creator
    identity is an embedding), whose timing head is used.

Two modes (TRAIN_MODE):
  full      train from scratch, with rolling-origin evaluation against the
            baselines. Weekly, and whenever the code changes.
  finetune  start from the published model's weights and continue training
            on the latest windows, then refresh every forecast. Run whenever a
            channel publishes a new long-form upload (see watch_uploads.py).
            Falls back to `full` if the published checkpoint does not fit.

Timing: the model's timing head gives the centre of log1p(days to the next
upload). creator_timing turns that into a distribution, fitted to the model's
held-out errors in the rolling-origin folds, which the page conditions on the
days already elapsed (see creator_timing.py).

Held-out protocol (full mode): rolling-origin. All windows are ordered by
publication date; each of N_FOLDS folds trains on everything before its
origin and tests on the block right after. Two baselines are scored on the
same blocks: persistence and a frequency model (creator's stay rate;
otherwise countries in proportion to past visits plus corpus popularity).

Environment:
  YOUTUBE_API_KEY    required unless CORPUS_PATH is set
  TRAIN_MODE         full | finetune (default full)
  PREV_DIR           the currently published artifacts (checkpoint, metadata)
  OUT_DIR            where to write the new artifacts
  EMB_CACHE          .npz cache of sentence embeddings, keyed by upload
  TRIGGER_UPLOADS    JSON list of the uploads that triggered a fine-tune
  CORPUS_PATH, DRY_RUN=1   offline: data path, labels and baselines only

Run:  YOUTUBE_API_KEY=... python scripts/train_and_export.py
"""
import gzip
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import creator_geo as G  # noqa: E402
import creator_dest as CD  # noqa: E402
import creator_features as CF  # noqa: E402
import creator_forward as FW  # noqa: E402
import creator_stay as CS  # noqa: E402
import creator_timing as TM  # noqa: E402
from creator_data import (CREATORS, DISPLAY_CREATORS, MIN_VIDEOS, ORIGINAL_CREATORS,  # noqa: E402
                          fetch_raw_videos, require_api_key, resolve_channel_id)

OUT_DIR = Path(os.environ.get("OUT_DIR", "creator-predictor"))
PREV_DIR = Path(os.environ.get("PREV_DIR", "/nonexistent"))
EMB_CACHE = os.environ.get("EMB_CACHE", "")
MODE = os.environ.get("TRAIN_MODE", "full").strip() or "full"
SEED = 17
HALFLIFE_DAYS = 365.0        # 180 days was tried in Dec 2026: worse held out (see ABLATIONS);
                             # the stay calibration (creator_stay.py) handles recent change
N_FOLDS = 4
RECENT_FOLDS = 2           # per-channel report: the last two held-out folds
# Rolling-origin folds start on fixed dates, so runs with different channel
# sets are scored on the same held-out uploads of the channels they share.
FOLD_STARTS = ["2021-08-15", "2022-06-15", "2023-09-01", "2025-02-01"]
# Ablations, scored on the same folds and not published.
NEW_FEATURE_COLS = list(range(13, 19))     # stay shares, distinct countries, title cues
RUN_ABLATIONS = False      # True re-scores the variants below on the same folds (~10 min).
# Dec 2026 result for adding channels and the transition prior (held-out
# Sep 2023 - Dec 2026, with the stay calibration), log loss on the six shown
# channels / the 17 original ones:
#   17 original channels           3.078 / 2.694
#   17 original + transition prior 3.082 / 2.695
#   all 27 channels                3.063 / 2.657   <- kept
#   all 27 + transition prior      3.063 / 2.656
# The moved-to country's top-5 rate for the six stayed at 29% throughout (27.8%
# with the prior), so the prior stays off; its plumbing is kept for later tries.
USE_TRANSITION_PRIOR = False
USE_NAMED = True           # countries named in the latest uploads' text (cand_feats)
# Refit the move weights before training (warm_start_move), and per creator?
# Dec 2026, held-out Sep 2023 - Dec 2026, six shown / 17 original channels,
# moved-to country in the top 5 (log loss, with the stay calibration):
#   before                                  29.3% (3.064) / 31.1% (2.656)
#   named countries, weights untouched      32.8% (3.022) / 34.3% (2.598)  <- kept
#   named countries, shared weights refit   32.8% (3.022) / 34.1% (2.597)
#   named countries, per-creator refit      32.8% (3.039) / 34.3% (2.604)
#   per-creator refit, no named countries   25.8% (3.075) / 30.5% (2.660)
# Per-creator move weights did not help held out; the refit stays off.
USE_MOVE_WARM = False
ABLATIONS = [
    {"label": "before: move weights untouched, no named countries", "move_warm": False, "use_named": False},
    {"label": "named countries, move weights untouched", "move_warm": False, "use_named": True},
    {"label": "named countries, shared move weights refitted", "move_warm": True, "use_named": True,
     "move_lam": 1e9},
]
# The destination model's text inputs: each upload's title, tags and
# description embedded and compared with every country's vector
# (creator_dest.embed_texts). Off until the walk-forward test says they help.
USE_TEXT_SIM = False
DEST_EMB_CACHE = os.environ.get("DEST_EMB_CACHE", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
TOP_K_COUNTRIES = 8
TRAINED_IDS_PER_CREATOR = 40      # what watch_uploads.py compares new uploads against


def load_corpus():
    """({creator: [raw record]}, {creator: channel id}) from the API, or from a
    dump when CORPUS_PATH is set."""
    path = os.environ.get("CORPUS_PATH")
    if path:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            dump = json.load(f)
        print(f"corpus from {path} (dumped {dump['dumped_utc']})")
        return ({n: d["videos"] for n, d in dump["creators"].items()},
                {n: d["channel_id"] for n, d in dump["creators"].items()})
    api_key = require_api_key()
    coverage, out, ids, failed = Counter(), {}, {}, {}
    for name, spec in CREATORS.items():
        try:
            cid = resolve_channel_id(spec, api_key)
            out[name] = fetch_raw_videos(cid, api_key, coverage)
            ids[name] = cid
            print(f"[{name}] {cid}: {len(out[name])} long-form uploads", flush=True)
        except SystemExit as exc:
            print(f"[{name}] SKIPPED: {exc}", flush=True)
            failed[name] = str(exc)
    # A channel that fails for a passing reason (the API's daily quota, a
    # server error) would leave a model trained without it, and the upload
    # watcher would then stop checking that channel. Better to publish nothing
    # and let the next run retry. (Dec 30 2026: a run during an exhausted
    # quota published a model of 17 of the 27 channels.) A channel that is
    # gone (404) is skipped as before.
    transient = [n for n, e in failed.items()
                 if any(k in e.lower() for k in ("quota", "ratelimit", "http 5", "timed out", "connection"))]
    if transient:
        raise SystemExit(f"YouTube API failed for {len(transient)} channel(s) ({', '.join(transient)}), "
                         f"most likely the daily quota; stopping without publishing.")
    total = coverage.pop("_total", 0) or 1
    print("  field coverage: " + ", ".join(
        f"{k} {v / total:.1%}" for k, v in sorted(coverage.items(), key=lambda kv: -kv[1])))
    return out, ids


def _load_emb_cache():
    if not EMB_CACHE or not os.path.exists(EMB_CACHE):
        return {}
    z = np.load(EMB_CACHE, allow_pickle=False)
    return {k: (h, v) for k, h, v in zip(z["keys"], z["hashes"], z["vecs"])}


def embed_all(per_creator, creator_names):
    """Global embedding table: row 0 is padding, then every upload in creator
    order. Returns (table, {creator: offset of its first upload}).

    Embeddings are cached per upload and recomputed only when the text changes,
    so a fine-tune embeds just the new uploads. Everything is rounded to
    float16, cached or not, so the model always sees the same precision."""
    texts, keys, offsets = [], [], {}
    for name in creator_names:
        offsets[name] = 1 + len(texts)
        for v in per_creator[name]:
            texts.append(CF.embed_text(v))
            keys.append(v["video_id"])
    if DRY_RUN:
        rng = np.random.default_rng(SEED)
        vecs = rng.normal(size=(len(texts), 384)).astype(np.float32) * 0.05
    else:
        cache = _load_emb_cache()
        hashes = [hashlib.sha1(t.encode("utf-8")).hexdigest()[:16] for t in texts]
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
            embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
            vecs[need] = embedder.encode([texts[i] for i in need], normalize_embeddings=True,
                                         batch_size=64, show_progress_bar=False)
        vecs = vecs.astype(np.float16).astype(np.float32)
        print(f"embeddings: {len(need)} computed, {len(texts) - len(need)} from cache")
        if EMB_CACHE:
            os.makedirs(os.path.dirname(EMB_CACHE) or ".", exist_ok=True)
            np.savez(EMB_CACHE, keys=np.array(keys), hashes=np.array(hashes),
                     vecs=vecs.astype(np.float16))
    table = np.concatenate([np.zeros((1, 384), np.float32), vecs])
    return table, offsets


def date_split(rows, frac):
    ordered = sorted(rows, key=lambda r: r["date"])
    cut = max(1, int(len(ordered) * frac))
    return ordered[:cut], ordered[cut:]


def mean_metrics(folds, keys):
    out = {}
    for k in keys:
        vals = [m[k] for m in folds if k in m]
        out[k] = round(float(np.mean(vals)), 4) if vals else None
    return out


def country_card(iso3):
    c = G.COUNTRIES[iso3]
    return {"iso3": iso3, "name": c["name"], "flag": c["flag"], "region": G.region_of(iso3)}


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def mask_rows(rows, cols):
    """Rows with the given numeric-feature columns zeroed (for ablations)."""
    if not cols:
        return rows
    out = []
    for r in rows:
        num = [list(x) for x in r["num"]]
        for x in num:
            for c in cols:
                x[c] = 0.0
        out.append({**r, "num": num})
    return out


def fold_origins(rows):
    """Indices where each fold's held-out block starts (rows sorted by date)."""
    starts = [datetime.fromisoformat(d).replace(tzinfo=timezone.utc) for d in FOLD_STARTS]
    return [next(i for i, r in enumerate(rows) if r["date"] >= st) for st in starts] + [len(rows)]


def dest_rows(dm, corpus, rows, fallback):
    """Country distributions for windows from the destination model, matched by
    the predicted upload's id; windows it has no inputs for (no earlier
    country) keep `fallback` (the transformer's)."""
    P = np.array(fallback, dtype=float, copy=True)
    hit = [(i, corpus.index[r["vid"]]) for i, r in enumerate(rows) if r.get("vid") in corpus.index]
    if hit:
        ii, ee = (np.array(x) for x in zip(*hit))
        ps, pd = dm.predict_events(ee)
        P[ii] = dm.full(ps, pd, corpus.cur[ee])
    return P


def cv_eval(all_rows, emb, n_creators, fit_model, predict, label, halflife=None, balance=None,
            use_trans=None, use_named=None, move_warm=None, move_lam=None, log=True, corpus=None):
    """Rolling-origin folds for one training configuration. The transition
    prior is rebuilt for each fold from that fold's training windows only.
    With a corpus, the country distribution is the destination model's
    (fitted on the uploads before the fold) and the transformer supplies the
    timing; its own country forecast is scored alongside for comparison."""
    halflife = halflife or HALFLIFE_DAYS
    use_trans = USE_TRANSITION_PRIOR if use_trans is None else use_trans
    use_named = USE_NAMED if use_named is None else use_named
    move_warm = USE_MOVE_WARM if move_warm is None else move_warm
    if not use_named:
        all_rows = CF.strip_named(all_rows)
    origins = fold_origins(all_rows)
    cv = {"P": [], "F": [], "rows": [], "stay": [], "gap": [], "metrics": [], "freq": [], "epochs": [],
          "transformer": []}
    init = None
    for k in range(N_FOLDS):
        tr_rows, te_rows = all_rows[:origins[k]], all_rows[origins[k]:origins[k + 1]]
        T, Tc = CF.transition_tables(tr_rows, n_creators)
        tr_rows = CF.attach_transitions(tr_rows, T, Tc, use_trans)
        te_rows = CF.attach_transitions(te_rows, T, Tc, use_trans)
        span = f"{te_rows[0]['date']:%Y-%m}..{te_rows[-1]['date']:%Y-%m}"
        F_base = CF.frequency_baseline(tr_rows, te_rows, n_creators)
        cv["freq"].append(CF.score(F_base, te_rows, f"fold {k + 1} {span} frequency baseline", log=log))
        inner_tr, inner_val = date_split(tr_rows, 0.90)
        model, best_ep = fit_model(inner_tr, inner_val, emb, n_creators, halflife,
                                   quiet=True, seed=SEED, balance=balance, move_warm=move_warm,
                                   move_lam=move_lam)
        P, pg = predict(model, te_rows, emb)
        if corpus is not None:
            cv["transformer"].append(CF.score(P, te_rows, f"fold {k + 1} {span} transformer (ep {best_ep})",
                                              log=log))
            t_k = te_rows[0]["date"].timestamp()
            dm = CD.Model(corpus).fit(np.nonzero(corpus.t < t_k)[0], t_k, init=init)
            init = dm.choice
            P = dest_rows(dm, corpus, te_rows, P)
        m = CF.score(P, te_rows, f"fold {k + 1} {span} {label} (ep {best_ep})", log=log)
        m["gap_mae_days"] = round(float(np.abs(pg - np.array([r["raw_gap"] for r in te_rows])).mean()), 2)
        cv["metrics"].append(m)
        cv["epochs"].append(best_ep)
        cv["P"].append(P)
        cv["F"].append(F_base)
        cv["rows"].append(te_rows)
        cv["stay"].append(CS.collect(P, pg, te_rows))
        cv["gap"].append((np.array([r["creator"] for r in te_rows]),
                          np.array([r["y_gap"] for r in te_rows], dtype=np.float64),
                          np.log1p(np.maximum(pg.astype(np.float64), -0.999))))
    return cv


def summarize(cv, creator_names, shown, log=True):
    """Timing spread, stay calibration (kept only if it helps held out) and the
    per-channel report on the last RECENT_FOLDS folds, raw and calibrated."""
    spread, gap_cal = TM.evaluate(cv["gap"], creator_names)
    # Safety net: a timing head that did not train (Dec 2026: a model kept from
    # before its first epoch) shows up here first. Better to publish nothing.
    hold = gap_cal.get("last_fold_holdout", {})
    if hold.get("n") and not 0.3 <= hold.get("cover50", 0.5) <= 0.7:
        raise SystemExit(f"timing distribution fails the held-out check ({hold}); not publishing")
    rep_recal = CS.evaluate(cv["stay"], creator_names, spread["shape"], recal=True, focus=shown)
    rep_plain = CS.evaluate(cv["stay"], creator_names, spread["shape"], recal=False, focus=shown)

    def ll(rep, part, key):
        return rep[part].get(key, {}).get("logloss", float("inf"))
    # Keep the per-channel recalibration only if, held out, it helps both
    # overall and on the channels the page shows, and does not hurt the odds
    # after two weeks of silence.
    use_recal = (ll(rep_recal, "forecast_time", "recalibrated") < ll(rep_plain, "forecast_time", "raw") - 0.002
                 and ll(rep_recal, "forecast_time_shown", "recalibrated")
                 < ll(rep_plain, "forecast_time_shown", "raw") - 0.002
                 and rep_recal["after_silence"].get("14d", {}).get("elapsed_logloss", 0.0)
                 <= rep_plain["after_silence"].get("14d", {}).get("elapsed_logloss", 0.0) + 0.002)
    stay_cal = CS.fit(CS._concat(cv["stay"]), creator_names, recal=use_recal)
    stay_cal["recalibrated"] = use_recal

    recent_k = list(range(N_FOLDS - RECENT_FOLDS, N_FOLDS))
    rows_r = [r for k in recent_k for r in cv["rows"][k]]
    Pr = np.concatenate([cv["P"][k] for k in recent_k])
    Fr = np.concatenate([cv["F"][k] for k in recent_k])
    Pc = []
    for k in recent_k:                      # calibrated with the folds before k only
        cal_k = CS.fit(CS._concat(cv["stay"][:k]), creator_names, recal=use_recal)
        d = cv["stay"][k]
        p_new = np.full(len(cv["rows"][k]), np.nan)
        for j, i in enumerate(d["idx"]):
            p_new[i] = CS.apply(d["p"][j], creator_names[d["c"][j]], cal_k)
        Pk = cv["P"][k].copy()
        sel = [i for i in range(len(cv["rows"][k])) if not np.isnan(p_new[i])]
        Pk[sel] = CS.adjust_probs(cv["P"][k][sel], [cv["rows"][k][i] for i in sel], p_new[sel])
        Pc.append(Pk)
    Pc = np.concatenate(Pc)
    span = f"{rows_r[0]['date']:%Y-%m}..{rows_r[-1]['date']:%Y-%m}"
    groups = {"shown": [i for i, r in enumerate(rows_r) if creator_names[r["creator"]] in shown],
              "original": [i for i, r in enumerate(rows_r) if creator_names[r["creator"]] in ORIGINAL_CREATORS],
              "all": list(range(len(rows_r)))}
    recent = {"span": span}
    for who, PP in (("model", Pr), ("model_calibrated", Pc), ("frequency_baseline", Fr)):
        recent[who] = {g: CF.score(PP[np.array(ix, dtype=int)], [rows_r[i] for i in ix], log=False)
                       for g, ix in groups.items() if ix}
        recent[who]["channels"] = CF.per_channel(PP, rows_r, creator_names, only=shown)
    if log:
        print("\n  timing distribution, held-out check (cover50 ~0.5, cover80 ~0.8, by_cond_median ~0.5):")
        for part, rep in gap_cal.items():
            print(f"    {part}: {rep}")
        print("\n  stay-or-move calibration, held-out (each fold calibrated on the folds before it):")
        for label, rep in (("with per-channel recalibration", rep_recal),
                           ("model's own odds + elapsed-time update", rep_plain)):
            print(f"    {label}: at forecast time {rep['forecast_time']}")
            print(f"      the six shown, at forecast time: {rep['forecast_time_shown']}")
            for e, r in rep["after_silence"].items():
                print(f"      no upload for {e}: {r}")
        print(f"    -> per-channel recalibration {'kept' if use_recal else 'not kept (did not help held-out)'}")
        for who in ("model", "model_calibrated", "frequency_baseline"):
            tab = dict(recent[who]["channels"], **{"(the six shown)": recent[who].get("shown", {}),
                                                   "(original channels)": recent[who].get("original", {}),
                                                   "(all channels)": recent[who].get("all", {})})
            CF.print_channel_table(f"{who}, held-out {span}, per channel:", tab,
                                   shown + ["(the six shown)", "(original channels)", "(all channels)"])
    return {"spread": spread, "gap_cal": gap_cal, "stay_cal": stay_cal, "recent": recent,
            "stay_check": {"with_recalibration": rep_recal, "elapsed_update_only": rep_plain,
                           "recalibration_kept": use_recal}}


def full_train(all_rows, emb, creator_names, fit_model, predict, corpus=None):
    """Rolling-origin evaluation, then a from-scratch fit on everything.
    Returns (model, metrics, timing spread, stay calibration)."""
    keys = ("top1", "top3", "top5", "nll", "persistence_top1", "move_top5", "move_rate",
            "region_top1", "region_top3", "stay_auc", "top1_km_mean", "expected_km_mean",
            "gap_mae_days")
    print(f"\nrolling-origin evaluation ({N_FOLDS} folds starting {', '.join(FOLD_STARTS)}):")
    if fit_model is None:
        origins = fold_origins(all_rows)
        freq = [CF.score(CF.frequency_baseline(all_rows[:origins[k]], all_rows[origins[k]:origins[k + 1]],
                                               len(creator_names)), all_rows[origins[k]:origins[k + 1]],
                         f"fold {k + 1} frequency baseline") for k in range(N_FOLDS)]
        return None, {"baseline_frequency_mean": mean_metrics(freq, keys)}, None, None

    cv = cv_eval(all_rows, emb, len(creator_names), fit_model, predict, "model", corpus=corpus)
    freq_mean = mean_metrics(cv["freq"], keys)
    model_mean = mean_metrics(cv["metrics"], keys)
    print(f"\n  MEAN frequency baseline: {freq_mean}")
    if cv["transformer"]:
        print(f"  MEAN transformer:        {mean_metrics(cv['transformer'], keys)}")
    print(f"  MEAN model:              {model_mean}")
    print("  model - baseline: " + ", ".join(
        f"{k} {model_mean[k] - freq_mean[k]:+.4f}" for k in
        ("top1", "top3", "top5", "nll", "move_top5", "region_top1", "stay_auc")
        if model_mean.get(k) is not None and freq_mean.get(k) is not None))
    metrics = {"rolling_origin_mean": model_mean, "rolling_origin_folds": cv["metrics"],
               "baseline_frequency_mean": freq_mean, "baseline_frequency_folds": cv["freq"]}
    if cv["transformer"]:
        metrics["transformer_rolling_origin_mean"] = mean_metrics(cv["transformer"], keys)

    shown = [c for c in DISPLAY_CREATORS if c in creator_names]
    summ = summarize(cv, creator_names, shown)
    metrics["gap_calibration"] = summ["gap_cal"]
    metrics["stay_calibration_check"] = summ["stay_check"]
    metrics["recent_by_channel"] = summ["recent"]

    # Which changes carry their weight, scored on the same held-out uploads of
    # the channels shared by every variant.
    if RUN_ABLATIONS:
        abl = {}
        print("\nablations (held-out " + summ["recent"]["span"] + "; 'cal' = with the stay calibration):")
        for a in ABLATIONS:
            keep = {creator_names.index(c) for c in ORIGINAL_CREATORS if c in creator_names}
            rows_a = [r for r in all_rows if r["creator"] in keep] if a.get("only_original") else all_rows
            cv_a = cv_eval(rows_a, emb, len(creator_names), fit_model, predict, a["label"],
                           use_trans=a.get("use_trans"), use_named=a.get("use_named"),
                           move_warm=a.get("move_warm"), move_lam=a.get("move_lam"), log=False)
            s_a = summarize(cv_a, creator_names, shown, log=False)
            abl[a["label"]] = {who: {g: s_a["recent"][who].get(g, {}) for g in ("shown", "original", "channels")}
                               for who in ("model", "model_calibrated")}
            abl[a["label"]]["mean_all_folds"] = mean_metrics(cv_a["metrics"], keys)
        abl["current configuration"] = {who: {g: summ["recent"][who].get(g, {}) for g in ("shown", "original", "channels")}
                                        for who in ("model", "model_calibrated")}
        abl["current configuration"]["mean_all_folds"] = model_mean
        cols = ("p_stay_mean", "stay_call_acc", "top1", "top5", "move_top5", "region_top1", "nll")
        print("    " + f"{'':62}" + "".join(f"{c:>14}" for c in cols))
        for label, r in abl.items():
            for who in ("model", "model_calibrated"):
                for part in ("shown", "original"):
                    m = r[who][part]
                    tag = f"{label[:40]} | {'cal' if who == 'model_calibrated' else 'raw'} | {part}"
                    print("    " + f"{tag:62}" + "".join(
                        f"{(m.get(c) if m.get(c) is not None else float('nan')):>14.3f}" for c in cols))
        metrics["ablations"] = abl

    T, Tc = CF.transition_tables(all_rows, len(creator_names))
    rows_t = CF.attach_transitions(all_rows if USE_NAMED else CF.strip_named(all_rows), T, Tc,
                                   USE_TRANSITION_PRIOR)
    final_tr, final_val = date_split(rows_t, 0.90)
    epochs = int(np.median(cv["epochs"])) if cv["epochs"] else 30
    print(f"\nfinal fit on all {len(all_rows)} windows (median fold best epoch {epochs}):")
    model, _ = fit_model(final_tr, final_val, emb, len(creator_names), HALFLIFE_DAYS,
                         max_epochs=max(15, epochs + 10), seed=SEED, move_warm=USE_MOVE_WARM)
    P_train, _ = predict(model, final_tr, emb)
    metrics["train_fit"] = CF.score(P_train, final_tr, "train (fit check)")
    return model, metrics, summ["spread"], summ["stay_cal"]


def main():
    global MODE
    np.random.seed(SEED)
    started = datetime.now(timezone.utc)
    raw, channel_ids = load_corpus()
    # Forward check: forecasts logged so far, and each upload's text as first seen.
    fwd_log, snaps = FW.load(PREV_DIR)
    n_snap = FW.add_snapshots(raw, snaps, started)
    FW.apply_snapshots(raw, snaps)
    print(f"text snapshots: {len(snaps)} kept, {n_snap} new")

    # ---- labels ----------------------------------------------------------
    summary = G.label_corpus(raw)
    print(f"\nlabels: {dict(summary)}")
    creator_names, per_creator = [], {}
    for name, vids in raw.items():
        if len(vids) < MIN_VIDEOS:
            print(f"[{name}] SKIPPED: only {len(vids)} long-form uploads")
            continue
        creator_names.append(name)
        per_creator[name] = CF.prepare(vids)
        src = Counter(v["label_source"] for v in vids)
        unk = sum(v["country"] == "UNK" for v in vids)
        print(f"  {name:18} {len(vids):4d} uploads  UNK {unk / len(vids):5.1%}  "
              f"countries {len({v['country'] for v in vids} - {'UNK'}):3d}  "
              f"sources {dict(src.most_common(4))}")
    # Recent uploads on the displayed channels that no evidence places: the
    # ones to read and add to label_overrides.json.
    cutoff = datetime.now(timezone.utc) - timedelta(days=365)
    todo = [(n, v) for n in creator_names if n in DISPLAY_CREATORS for v in per_creator[n]
            if v["country"] == "UNK" and v["ts"] >= cutoff]
    if todo:
        print(f"  unplaced uploads on displayed channels, last 12 months ({len(todo)}):")
        for n, v in todo:
            print(f"    {n:18} {v['date']} {v['video_id']}  {v['title'][:60]}")
    seen = Counter(v["country"] for n in creator_names for v in per_creator[n]
                   if v["country"] != "UNK")
    print(f"  {sum(seen.values())} labelled uploads across {len(seen)} countries "
          f"({sum(1 for x in seen.values() if x >= 20)} with 20+); "
          f"vocabulary {CF.C - 1} countries + UNK")

    # ---- rows -------------------------------------------------------------
    emb_table, offsets = embed_all(per_creator, creator_names)
    all_rows, last_rows, forecast_rows = [], [], {}
    for c_idx, name in enumerate(creator_names):
        rows = CF.build_rows(per_creator[name], c_idx, offsets[name])
        all_rows.extend(rows)
        last_rows.append(rows[-1])
        forecast_rows[name] = CF.forecast_row(per_creator[name], c_idx, offsets[name])
    all_rows.sort(key=lambda r: r["date"])
    print(f"\nwindows: {len(all_rows)} across {len(creator_names)} creators")
    # Other creators' moves out of each country, from every window: for the
    # fine-tune and the forecasts (the folds and the final fit in full_train
    # rebuild it from their own training windows).
    T_all, Tc_all = CF.transition_tables(all_rows, len(creator_names))
    if not USE_NAMED:
        last_rows = CF.strip_named(last_rows)
        forecast_rows = {n: CF.strip_named([r])[0] for n, r in forecast_rows.items()}
    rows_t = CF.attach_transitions(all_rows if USE_NAMED else CF.strip_named(all_rows), T_all, Tc_all,
                                   USE_TRANSITION_PRIOR)
    last_rows = CF.attach_transitions(last_rows, T_all, Tc_all, USE_TRANSITION_PRIOR)
    forecast_rows = {n: CF.attach_transitions([r], T_all, Tc_all, USE_TRANSITION_PRIOR)[0]
                     for n, r in forecast_rows.items()}

    if DRY_RUN:
        full_train(all_rows, None, creator_names, None, None)
        print("\nDRY_RUN: stopping before training/export.")
        return

    # Destination model inputs: every upload, in publication order across channels.
    sem = CD.load_semantics()
    text_emb = CD.embed_texts(per_creator, creator_names, DEST_EMB_CACHE) if USE_TEXT_SIM and sem is not None else None
    corpus = CD.from_per_creator(per_creator, creator_names, sem=sem, borders=CD.load_borders(), text_emb=text_emb)
    print(f"destination model: {len(corpus.y)} uploads with a known previous country; "
          f"pretrained country representations {'on' if sem is not None else 'missing'}; "
          f"upload-text inputs {'on' if corpus.text is not None else 'off'}")

    import torch
    from creator_model import (check_onnx_parity, export_onnx, finetune_model, fit_model,
                               load_checkpoint, nll_on, predict, save_checkpoint)
    torch.manual_seed(SEED)
    emb = torch.from_numpy(emb_table)
    prev_meta = read_json(PREV_DIR / "metadata.json", {})
    triggers = read_json_str(os.environ.get("TRIGGER_UPLOADS", ""), [])

    # ---- model: fine-tune the published one, or train from scratch ----------
    model, finetune_info = None, None
    if MODE == "finetune":
        model, why = load_checkpoint(PREV_DIR / "model_state.pt", creator_names)
        if model is None:
            print(f"\nfine-tune not possible ({why}): falling back to a full retrain")
            MODE = "full"
    if MODE == "finetune":
        recent = [r for r in rows_t if r["y"] != CF.UNK][-300:]
        before = nll_on(model, recent, emb)
        before_last = nll_on(model, last_rows, emb)
        model, n_ft = finetune_model(model, rows_t, emb)
        after = nll_on(model, recent, emb)
        after_last = nll_on(model, last_rows, emb)
        print(f"\nfine-tuned on {n_ft} windows from the last 365 days: "
              f"NLL on the newest 300 windows {before:.3f} -> {after:.3f}; "
              f"on each channel's newest upload {before_last:.3f} -> {after_last:.3f}")
        metrics = {k: v for k, v in (prev_meta.get("metrics") or {}).items()
                   if k != "finetune"}
        finetune_info = {"windows": n_ft, "nll_recent_before": round(before, 4),
                         "nll_recent_after": round(after, 4),
                         "nll_newest_before": round(before_last, 4),
                         "nll_newest_after": round(after_last, 4)}
        metrics["finetune"] = finetune_info
        last_full = prev_meta.get("last_full_train_utc") or prev_meta.get("last_trained_utc")
        # Timing spread and stay calibration are refitted with each full
        # train; a fine-tune keeps the last ones.
        spread = prev_meta.get("gap_spread")
        if not (isinstance(spread, dict) and "shape" in spread):
            spread = TM.fit_spread({}, creator_names)
        stay_cal = prev_meta.get("stay_calibration")
        if not (isinstance(stay_cal, dict) and "_pooled" in stay_cal):
            stay_cal = CS.IDENTITY
    else:
        model, metrics, spread, stay_cal = full_train(all_rows, emb, creator_names,
                                                      fit_model, predict, corpus=corpus)
        last_full = started.strftime("%Y-%m-%d %H:%M UTC")

    # The destination model is refitted on every run (seconds), from where the
    # last run left its country-representation corrections and coefficients.
    prev_state = read_json(PREV_DIR / "dest_state.json", None)
    if not (isinstance(prev_state, dict) and prev_state.get("creators") == creator_names):
        prev_state = None
    dm = CD.Model(corpus).fit(np.arange(len(corpus.y)), started.timestamp(), init=prev_state)
    metrics["destination_model"] = dm.describe()
    print(f"\ndestination model fitted on {len(corpus.y)} uploads "
          f"({'warm start from the last run' if dm.choice['warm'] else 'cold start'}); copy weights "
          + ", ".join(f"{k} {v:.2f}" for k, v in metrics["destination_model"]["copy_weights"].items()))

    P_last, _ = predict(model, last_rows, emb)
    P_last = dest_rows(dm, corpus, last_rows, P_last)
    metrics.update({
        "granularity": "country",
        "last_video_per_channel": CF.score(P_last, last_rows, "last video/channel"),
        "halflife_days": HALFLIFE_DAYS,
        "n_creators": len(creator_names),
        "n_windows": len(all_rows),
        "n_labelled_uploads": int(sum(seen.values())),
        "n_countries_seen": len(seen),
        "label_sources": {k: int(v) for k, v in summary.items()},
    })

    # ---- inference: forecasts for every creator -----------------------------
    print("\nforecast: next upload for each creator")
    names = list(forecast_rows)
    P_fc, gap_fc = predict(model, [forecast_rows[nm] for nm in names], emb)
    fc_cur = {}
    for i, name in enumerate(names):
        ci = creator_names.index(name)
        if ci in corpus.fc:
            X, xs, c0 = corpus.fc[ci]
            ps, pd = dm.predict(X[None], xs[None], np.array([c0]), np.array([ci]))
            P_fc[i] = dm.full(ps, pd, np.array([c0]))[0]
            fc_cur[name] = c0
    forecasts = {}
    as_of = datetime.now(timezone.utc)
    for i, name in enumerate(names):
        p = P_fc[i].copy()
        p[CF.UNK] = 0.0
        p /= p.sum()
        last = per_creator[name][-1]
        cur = fc_cur.get(name, forecast_rows[name]["cur"])
        cur_iso = CF.VOCAB[cur] if cur != CF.UNK else None
        # Stay odds as the page shows them: recalibrated, and conditioned on the
        # days since the last upload (see creator_stay.py).
        elapsed_now = max(0.0, (as_of - last["ts"]).total_seconds() / 86400.0)
        p_stay_model = float(p[cur]) if cur_iso else None
        if cur_iso:
            g_raw = float(np.log1p(max(-0.999, float(gap_fc[i]))))
            p_new = CS.apply(p_stay_model, name, stay_cal, elapsed_now, g_raw, spread["shape"])
            p = CS.adjust_probs(p[None, :], [forecast_rows[name]], np.array([p_new]))[0]
        order = [j for j in np.argsort(-p) if j != CF.UNK][:TOP_K_COUNTRIES]
        region_p = p @ CF.REGION_ONEHOT
        r_order = np.argsort(-region_p)[:3]
        # Timing as of now: the distribution conditioned on the days elapsed.
        sp = spread.get(name) or spread["_pooled"]
        centre = float(np.log1p(max(-0.999, float(gap_fc[i])))) + sp["m"]
        elapsed = elapsed_now
        d25, d50, d75 = (TM.conditional_days(q, elapsed, centre, sp["s"], spread["shape"])
                         for q in (0.25, 0.5, 0.75))
        days = d50 - elapsed
        eta = last["ts"] + timedelta(days=d50)
        forecasts[name] = {
            "last_video": last["title"][:90],
            "last_published": last["date"],
            "current_country": country_card(cur_iso) if cur_iso else None,
            "p_stay": round(float(p[cur]), 4) if cur_iso else None,
            "p_stay_model": round(p_stay_model, 4) if cur_iso else None,
            "top_countries": [{**country_card(CF.VOCAB[j]), "prob": round(float(p[j]), 4)}
                              for j in order],
            "top_regions": [{"region": CF.REGIONS[r], "name": G.REGION_NAMES[CF.REGIONS[r]],
                             "prob": round(float(region_p[r]), 4)} for r in r_order],
            "as_of": as_of.strftime("%Y-%m-%d"),
            "days_since_last": round(elapsed, 1),
            "days_until_next": round(days, 1),
            "expected_next_upload": eta.strftime("%Y-%m-%d"),
            "expected_range_50": [(last["ts"] + timedelta(days=d)).strftime("%Y-%m-%d")
                                  for d in (d25, d75)],
        }
        shown = "  ".join(f"{c['name']} {c['prob']:.0%}" for c in forecasts[name]["top_countries"][:4])
        print(f"  {name:18} now={cur_iso or '?':4} P(stay)={forecasts[name]['p_stay']}  "
              f"next: {shown}  in ~{days:.0f}d ({eta:%Y-%m-%d})")
        FW.record(fwd_log, name, as_of, as_of.strftime("%Y%m%dT%H%M%SZ"), last, cur_iso,
                  float(p[cur]) if cur_iso else None, p, CF.VOCAB)

    # ---- forward check: forecasts scored on uploads made after them ---------
    n_scored = FW.score(fwd_log, per_creator, len(CF.VOCAB))
    fwd = FW.summary(fwd_log, [c for c in DISPLAY_CREATORS if c in creator_names])
    metrics["forward_check"] = fwd
    print(f"\nforward check since {fwd['since']} ({n_scored} newly scored): "
          f"all {fwd['all']} | six shown {fwd['shown']}")

    # ---- export ----------------------------------------------------------------
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    onnx_path = OUT_DIR / "travel_predictor.onnx"
    export_onnx(model, onnx_path)
    worst = check_onnx_parity(model, onnx_path, [forecast_rows[nm] for nm in names], emb)
    print(f"\nONNX vs torch on the forecast inputs: max |diff| = {worst:.2e}")
    if worst > 1e-3:
        raise SystemExit("ONNX export disagrees with the torch model; not publishing.")
    metrics["onnx_parity_max_abs_diff"] = float(f"{worst:.2e}")
    updated = datetime.now(timezone.utc)
    save_checkpoint(model, OUT_DIR / "model_state.pt", creator_names,
                    {"mode": MODE, "updated_utc": updated.isoformat(),
                     "last_full_train_utc": last_full})

    display = [c for c in DISPLAY_CREATORS if c in creator_names]
    recent = {}
    for name in display:
        vids = per_creator[name]
        fr = forecast_rows[name]
        start = max(0, len(vids) - CF.CONTEXT)
        i_fc = names.index(name)
        p_raw = P_fc[i_fc].copy()
        p_raw[CF.UNK] = 0.0
        p_raw /= p_raw.sum()
        cur_fc = fc_cur.get(name, fr["cur"])
        recent[name] = {
            # The forecast the page shows, before it adjusts the stay odds for
            # the days elapsed: the country distribution as the model gives it
            # (countries under 1e-6 left out), the current country, and the
            # timing model's centre, log1p(days to the next upload).
            "country_probs": {CF.VOCAB[j]: round(float(p_raw[j]), 6) for j in np.argsort(-p_raw)
                              if j != CF.UNK and p_raw[j] >= 1e-6},
            "current_country": CF.VOCAB[cur_fc] if cur_fc != CF.UNK else None,
            "log_gap": round(float(np.log1p(max(-0.999, float(gap_fc[i_fc])))), 6),
            "videos": [{"title": v["title"], "date": v["date"],
                        "published": v["ts"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "country": v["country"],
                        "label_source": v["label_source"], "embed_text": CF.embed_text(v)}
                       for v in vids[start:]],
            # Per-upload numeric features, aligned with `videos`. Precomputed
            # here so the page cannot build them differently.
            "num_feats": [[round(x, 6) for x in row]
                          for row in CF.step_features(vids)[start:]],
            "hist_counts": {CF.VOCAB[j]: int(fr["hist"][j]) for j in np.nonzero(fr["hist"])[0]},
            # Model input cand_feats, nonzero rows only: countries named in the
            # latest uploads' text, other creators' moves from the current country.
            "cand_feats": CF.cand_sparse(fr),
        }

    country_info = {c: {"name": G.COUNTRIES[c]["name"], "flag": G.COUNTRIES[c]["flag"],
                        "a2": G.COUNTRIES[c]["a2"], "num": G.COUNTRIES[c]["num"],
                        "region": G.region_of(c),
                        "lat": G.COUNTRIES[c]["lat"], "lon": G.COUNTRIES[c]["lon"]}
                    for c in CF.VOCAB[1:]}
    with open(OUT_DIR / "metadata.json", "w", encoding="utf-8") as f:
        json.dump({
            "model_version": updated.strftime("%Y%m%dT%H%M%SZ"),
            "update_mode": MODE,
            "updated_utc": updated.strftime("%Y-%m-%d %H:%M UTC"),
            "last_trained_utc": updated.strftime("%Y-%m-%d %H:%M UTC"),
            "last_full_train_utc": last_full,
            "trigger_uploads": triggers,
            "creators": creator_names,
            "display_creators": display,
            "countries": CF.VOCAB,
            "country_info": country_info,
            "regions": CF.REGIONS,
            "region_names": {r: G.REGION_NAMES[r] for r in CF.REGIONS},
            "window_size": CF.CONTEXT,
            "num_features": CF.NUM_FEATURES,
            "metrics": metrics,
            # Timing: y = log1p(days to the next upload) = model output + m + s * E,
            # E drawn from `shape` (quantile table); the page conditions it on the
            # days already elapsed. Gap history: completed gaps, for context.
            "gap_spread": spread,
            # Stay odds: recalibrated per channel and conditioned on the days
            # since the last upload; see creator_stay.py (apply) and the page.
            "stay_calibration": stay_cal,
            "gap_history": {n: TM.gap_history(per_creator[n], started) for n in display},
            # What watch_uploads.py checks new uploads against.
            "channel_ids": {n: channel_ids[n] for n in creator_names if n in channel_ids},
            "trained_video_ids": {n: [v["video_id"] for v in per_creator[n][-TRAINED_IDS_PER_CREATOR:]]
                                  for n in creator_names},
        }, f, indent=1, ensure_ascii=False)
    with open(OUT_DIR / "recent_sequences.json", "w", encoding="utf-8") as f:
        json.dump(recent, f, indent=1, ensure_ascii=False)
    with open(OUT_DIR / "dest_state.json", "w", encoding="utf-8") as f:
        json.dump(dict(dm.state(), creators=creator_names, updated_utc=updated.strftime("%Y-%m-%d %H:%M UTC")), f)
    FW.save(OUT_DIR, fwd_log, snaps)
    with open(OUT_DIR / "forecasts.json", "w", encoding="utf-8") as f:
        json.dump(forecasts, f, indent=2, ensure_ascii=False)
    print(f"\n[{MODE}] wrote {OUT_DIR}/{{travel_predictor.onnx,model_state.pt,metadata.json,"
          f"recent_sequences.json,forecasts.json}}")


def read_json_str(s, default):
    try:
        return json.loads(s) if s.strip() else default
    except ValueError:
        return default


if __name__ == "__main__":
    main()
